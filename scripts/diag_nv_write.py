#!/usr/bin/env python3
"""Write a single byte value to one Qualcomm NV item via DIAG_NV_WRITE_F (0x27).

Usage: diag_nv_write.py <port> <item> <value>
Only data[0] is set; the remaining 127 bytes are zero. Reads the item back afterwards.
"""

import struct
import sys

from diag_nv_read import DIAG_ERRORS, NV_STATUS, RawPort, transact


def nv_read(ser: RawPort, item: int) -> tuple[int, bytes]:
    resp = transact(
        ser, struct.pack("<BH", 0x26, item) + bytes(128) + struct.pack("<H", 0)
    )
    if resp[0] != 0x26:
        raise RuntimeError(
            f"read: DIAG error 0x{resp[0]:02x} {DIAG_ERRORS.get(resp[0], 'unknown')}"
        )
    return struct.unpack("<H", resp[131:133])[0], resp[3:131]


def main() -> None:
    port, item, value = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    with RawPort(port) as ser:
        status, data = nv_read(ser, item)
        print(
            f"before: NV {item} status={status} {NV_STATUS.get(status, '?')} value={data[0]}"
        )

        payload = bytes([value]) + bytes(127)
        resp = transact(
            ser, struct.pack("<BH", 0x27, item) + payload + struct.pack("<H", 0)
        )
        if resp[0] != 0x27:
            print(
                f"write: DIAG error 0x{resp[0]:02x} {DIAG_ERRORS.get(resp[0], 'unknown')}"
            )
            sys.exit(1)
        wstatus = struct.unpack("<H", resp[131:133])[0]
        print(
            f"write: NV {item} <- {value}, status={wstatus} {NV_STATUS.get(wstatus, '?')}"
        )

        status, data = nv_read(ser, item)
        print(
            f"after:  NV {item} status={status} {NV_STATUS.get(status, '?')} value={data[0]}"
        )


if __name__ == "__main__":
    main()
