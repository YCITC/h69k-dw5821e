#!/usr/bin/env python3
"""Read-only: copy one file out of the modem EFS over DIAG (EFS2 subsystem 0x13).

Usage: diag_efs_read.py <port> <efs path> <local output file>
Uses OPEN (O_RDONLY), READ (cmd 4) and CLOSE only.
"""

import struct
import sys

from diag_nv_read import RawPort, transact

EFS = 0x13
OPEN, CLOSE, READ = 2, 3, 4
CHUNK = 512


def main() -> None:
    port, path, out = sys.argv[1], sys.argv[2], sys.argv[3]
    with RawPort(port) as ser:
        resp = transact(
            ser,
            struct.pack("<BBH", 0x4B, EFS, OPEN)
            + struct.pack("<II", 0, 0)
            + path.encode()
            + b"\x00",
        )
        fd, err = struct.unpack("<iI", resp[4:12])
        if fd < 0 or err:
            sys.exit(f"open failed: fd={fd} errno={err}")
        data = bytearray()
        try:
            while True:
                resp = transact(
                    ser,
                    struct.pack("<BBH", 0x4B, EFS, READ)
                    + struct.pack("<III", fd, CHUNK, len(data)),
                )
                _, _, nread, err = struct.unpack("<iIII", resp[4:20])
                if err:
                    sys.exit(f"read failed at offset {len(data)}: errno={err}")
                data += resp[20 : 20 + nread]
                if nread < CHUNK:
                    break
        finally:
            transact(ser, struct.pack("<BBH", 0x4B, EFS, CLOSE) + struct.pack("<i", fd))
    with open(out, "wb") as f:
        f.write(data)
    print(f"read {len(data)} bytes from {path} -> {out}")


if __name__ == "__main__":
    main()
