#!/usr/bin/env python3
"""Send one raw DIAG packet (hex) and print the response.

Usage: diag_cmd.py <port> <hex payload>   e.g. diag_cmd.py /dev/ttyUSB3 "4b 0f 00 00"
"""

import sys

from diag_nv_read import RawPort, transact


def main() -> None:
    port, payload = sys.argv[1], bytes.fromhex(sys.argv[2])
    with RawPort(port) as ser:
        resp = transact(ser, payload)
    print(f"req:  {payload.hex(' ')}")
    print(f"resp: {resp.hex(' ')}")


if __name__ == "__main__":
    main()
