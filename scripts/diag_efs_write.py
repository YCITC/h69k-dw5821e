#!/usr/bin/env python3
"""WRITES to the modem: replace one EFS file with a local file over DIAG.

Usage: diag_efs_write.py <port> <efs path> <local file> <mode, octal, e.g. 100777>
OPEN (cmd 2, O_WRONLY|O_CREAT|O_TRUNC = 0o1101), WRITE (cmd 5) in 1024-byte chunks, CLOSE (cmd 3).
Packet layout follows P1sec/QCSuper efs_shell_commands/put.py.
"""

import struct
import sys

from diag_nv_read import RawPort, transact

EFS = 0x13
OPEN, CLOSE, WRITE = 2, 3, 5
O_WRONLY_CREAT_TRUNC = 0o1101
CHUNK = 1024


def main() -> None:
    port, path, local, mode = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4], 8)
    with open(local, "rb") as f:
        data = f.read()
    with RawPort(port) as ser:
        resp = transact(
            ser,
            struct.pack("<BBH", 0x4B, EFS, OPEN)
            + struct.pack("<iI", O_WRONLY_CREAT_TRUNC, mode)
            + path.encode()
            + b"\x00",
        )
        fd, err = struct.unpack("<iI", resp[4:12])
        if fd < 0 or err:
            sys.exit(f"open failed: fd={fd} errno={err}")
        try:
            for off in range(0, len(data), CHUNK):
                chunk = data[off : off + CHUNK]
                resp = transact(ser, struct.pack("<BBH", 0x4B, EFS, WRITE) + struct.pack("<iI", fd, off) + chunk)
                _, roff, written, err = struct.unpack("<iIiI", resp[4:20])
                if err or written != len(chunk) or roff != off:
                    sys.exit(f"write failed at offset {off}: written={written} errno={err}")
        finally:
            resp = transact(ser, struct.pack("<BBH", 0x4B, EFS, CLOSE) + struct.pack("<i", fd))
            print(f"close errno={struct.unpack('<I', resp[4:8])[0]}")
    print(f"wrote {len(data)} bytes from {local} -> {path}")


if __name__ == "__main__":
    main()
