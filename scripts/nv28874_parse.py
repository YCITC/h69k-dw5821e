#!/usr/bin/env python3
"""Parse a Qualcomm NV 28874 (RFNV_LTE_CA_BW_CLASS_COMBO_I) LTE CA combo file.

Format follows HandyMenny/uecapabilityparser ImportNvItem.kt (commit 8e32ffc):
- optional zlib wrapper (78 9C), then a 4-byte header (ignored)
- records: type:u16 LE, then 6 component slots
  slot = band:u16 LE, bw class:u8 (1=A, 2=B, 3=C, ...), mimo (0, 1 or 8 bytes)
- DL types 137 / 201 / 333 (mimo 0 / 1 / 8 bytes)
- UL types 138 / 202 / 334; each UL record pairs with the preceding DL record
- band 0 = empty slot

Usage:
  python3 nv28874_parse.py <file> [bands]
  bands: optional comma list, keep only combos whose DL bands are all in it
         (e.g. 1,3,7,8,28)

Output: one line per unique (DL, UL) pair, e.g. "DL 3A4-7A2-7A2  UL 3A".
"""

import struct
import sys
import zlib
from collections import Counter

DL_TYPES = {137: 0, 201: 1, 333: 8}
UL_TYPES = {138: 0, 202: 1, 334: 8}
MAX_CC = 6


def bw_class(b: int) -> str:
    return chr(b + 0x40) if b else ""


def read_record(data: bytes, pos: int, mimo_len: int) -> tuple[list, int]:
    comps = []
    for _ in range(MAX_CC):
        band, bc = struct.unpack_from("<HB", data, pos)
        pos += 3
        mimo = [x for x in data[pos : pos + mimo_len] if x]
        pos += mimo_len
        if not band:
            continue
        if mimo_len == 1 and mimo and mimo[0] > 10:
            mimo = [int(c) for c in str(mimo[0])]
        comps.append((band, bw_class(bc), sorted(set(mimo), reverse=True)))
    return comps, pos


def parse(path: str) -> tuple[Counter, list]:
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] == b"\x78\x9c":
        data = zlib.decompress(data)
    pos = 4
    types: Counter = Counter()
    combos = []
    dl: list = []
    while pos + 2 <= len(data):
        (t,) = struct.unpack_from("<H", data, pos)
        pos += 2
        types[t] += 1
        if t in DL_TYPES:
            dl, pos = read_record(data, pos, DL_TYPES[t])
        elif t in UL_TYPES:
            ul, pos = read_record(data, pos, UL_TYPES[t])
            if ul:
                combos.append((dl, ul))
        else:
            sys.exit(f"unknown record type {t} at offset {pos - 2}")
    return types, combos


def fmt(dl: list, ul: list) -> tuple[str, str]:
    dl_s = "-".join(
        f"{b}{c}{''.join(map(str, m))}" for b, c, m in sorted(dl, key=lambda x: x[0])
    )
    ul_s = "-".join(f"{b}{c}" for b, c, _ in ul)
    return dl_s, ul_s


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    bands = set(map(int, sys.argv[2].split(","))) if len(sys.argv) > 2 else None
    types, combos = parse(sys.argv[1])
    print(f"# record types: {dict(types)}, combos: {len(combos)}")
    seen: list = []
    for dl, ul in combos:
        if bands and not {b for b, _, _ in dl} <= bands:
            continue
        key = fmt(dl, ul)
        if key not in seen:
            seen.append(key)
    for dl_s, ul_s in seen:
        print(f"DL {dl_s:28s} UL {ul_s}")
    print(f"# unique DL/UL pairs: {len(seen)}")


if __name__ == "__main__":
    main()
