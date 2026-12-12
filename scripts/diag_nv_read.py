#!/usr/bin/env python3
"""Read-only Qualcomm DIAG NV item reader.

Sends DIAG_NV_READ_F (0x26) for the given NV items over the DIAG serial port.
Never writes anything to the modem.
"""

import os
import select
import struct
import sys
import termios
import tty


NV_STATUS = {
    0: "DONE (ok)",
    1: "BUSY",
    2: "BADCMD",
    3: "FULL",
    4: "FAIL",
    5: "NOTACTIVE (item not set)",
    6: "BADPARM",
    7: "READONLY",
    8: "BADTG",
    9: "NOMEM",
    10: "NOTALLOC",
}
DIAG_ERRORS = {
    0x13: "bad command",
    0x14: "bad parameters",
    0x15: "bad length",
    0x18: "bad mode",
    0x42: "bad security mode (SPC locked)",
}


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def hdlc_encode(payload: bytes) -> bytes:
    raw = payload + struct.pack("<H", crc16(payload))
    out = bytearray()
    for b in raw:
        if b in (0x7E, 0x7D):
            out += bytes([0x7D, b ^ 0x20])
        else:
            out.append(b)
    out.append(0x7E)
    return bytes(out)


def hdlc_decode(frame: bytes) -> bytes:
    out = bytearray()
    esc = False
    for b in frame:
        if esc:
            out.append(b ^ 0x20)
            esc = False
        elif b == 0x7D:
            esc = True
        else:
            out.append(b)
    if len(out) < 3:
        raise ValueError("frame too short")
    body, crc = bytes(out[:-2]), struct.unpack("<H", out[-2:])[0]
    if crc16(body) != crc:
        raise ValueError("CRC mismatch")
    return body


class RawPort:
    """Raw tty I/O; avoids pyserial's DTR/RTS ioctls, which the DIAG port rejects (EPIPE)."""

    def __init__(self, path: str, timeout: float = 3.0) -> None:
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
        tty.setraw(self.fd)
        termios.tcflush(self.fd, termios.TCIOFLUSH)
        self.timeout = timeout

    def write(self, data: bytes) -> None:
        os.write(self.fd, data)

    def read(self) -> bytes:
        r, _, _ = select.select([self.fd], [], [], self.timeout)
        return os.read(self.fd, 4096) if r else b""

    def flush_input(self) -> None:
        termios.tcflush(self.fd, termios.TCIFLUSH)

    def __enter__(self) -> "RawPort":
        return self

    def __exit__(self, *exc: object) -> None:
        os.close(self.fd)


def transact(ser: RawPort, payload: bytes) -> bytes:
    ser.flush_input()
    ser.write(hdlc_encode(payload))
    buf = bytearray()
    while True:
        chunk = ser.read()
        if not chunk:
            raise TimeoutError("no response")
        for b in chunk:
            if b == 0x7E:
                if buf:
                    return hdlc_decode(bytes(buf))
                continue
            buf.append(b)


def main() -> None:
    PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB3"
    ITEMS = [int(x) for x in sys.argv[2:]] or [453]
    with RawPort(PORT) as ser:
        # Sanity check: DIAG version info (cmd 0x00) confirms this is a DIAG port.
        resp = transact(ser, b"\x00")
        if resp[0] != 0x00:
            print(
                f"version request rejected: 0x{resp[0]:02x} {DIAG_ERRORS.get(resp[0], '')}"
            )
        else:
            print(
                f"DIAG port OK on {PORT}: {resp[1:12].rstrip(bytes(1)).decode(errors='replace')} "
                f"{resp[12:20].rstrip(bytes(1)).decode(errors='replace')}"
            )

        for item in ITEMS:
            req = struct.pack("<BH", 0x26, item) + bytes(128) + struct.pack("<H", 0)
            resp = transact(ser, req)
            if resp[0] != 0x26:
                print(
                    f"NV {item}: DIAG error 0x{resp[0]:02x} {DIAG_ERRORS.get(resp[0], 'unknown')}"
                )
                continue
            _, ritem = struct.unpack("<BH", resp[:3])
            data = resp[3:131]
            status = struct.unpack("<H", resp[131:133])[0]
            print(f"NV {ritem}: status={status} {NV_STATUS.get(status, '?')}")
            print(f"  first byte = {data[0]} (0x{data[0]:02x})")
            print(f"  data[0:16] = {data[:16].hex(' ')}")


if __name__ == "__main__":
    main()
