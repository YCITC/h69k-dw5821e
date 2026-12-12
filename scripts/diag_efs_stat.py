#!/usr/bin/env python3
"""Read-only: STAT one or more files in the modem EFS over DIAG (EFS2 cmd 15).

Usage: diag_efs_stat.py <port> <efs path> [<efs path> ...]
"""

import struct
import sys

from diag_nv_read import RawPort, transact

EFS, STAT = 0x13, 15


def main() -> None:
    port, paths = sys.argv[1], sys.argv[2:]
    with RawPort(port) as ser:
        for path in paths:
            resp = transact(ser, struct.pack("<BBH", 0x4B, EFS, STAT) + path.encode() + b"\x00")
            err, mode, size, nlink, atime, mtime, ctime = struct.unpack("<7I", resp[4:32])
            if err:
                print(f"{path}: errno={err}")
            else:
                print(f"{path}: mode={mode:o} size={size} nlink={nlink} mtime={mtime}")


if __name__ == "__main__":
    main()
