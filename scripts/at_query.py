#!/usr/bin/env python3
"""Send AT commands over a raw tty and print the replies (read-only queries).

Usage: at_query.py <port> <cmd> [<cmd> ...]
"""

import os
import select
import sys
import termios
import time
import tty


def query(fd: int, cmd: str, timeout: float = 3.0) -> str:
    termios.tcflush(fd, termios.TCIFLUSH)
    os.write(fd, (cmd + "\r").encode())
    out = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.3)
        if r:
            out += os.read(fd, 4096)
            if out.rstrip().endswith((b"OK", b"ERROR")) or b"+CME ERROR" in out:
                break
    return out.decode(errors="replace").replace("\r", "")


def main() -> None:
    port, cmds = sys.argv[1], sys.argv[2:]
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
    try:
        tty.setraw(fd)
        for cmd in cmds:
            print(f"=== {cmd}")
            print(query(fd, cmd).strip())
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
