
"""YS-Tech HID transport for Razer Barracuda X 1532:0550."""

import binascii
import fcntl
import os
import time

REPORT_SIZE = 64
REPORT_ID = 0x02

HIDIOCGINPUT = 0xC040480A


def crc16_xmodem(data: bytes) -> int:
    return binascii.crc_hqx(data, 0)


def build_report(frame: bytes) -> bytes:
    if len(frame) > 59:
        raise ValueError("Frame too large")

    report = bytearray(REPORT_SIZE)
    report[0] = REPORT_ID
    report[1] = 0x80
    report[2] = len(frame)
    report[5:5 + len(frame)] = frame

    crc = crc16_xmodem(report)
    report[3:5] = crc.to_bytes(2, "little")

    return bytes(report)


def get_ack(fd: int) -> bytes:
    report = bytearray(REPORT_SIZE)
    report[0] = REPORT_ID

    fcntl.ioctl(fd, HIDIOCGINPUT, report, True)

    if report[0] != REPORT_ID:
        raise RuntimeError("Unexpected report ID")

    return bytes(report)


def send_frame(fd: int, frame: bytes):
    report = build_report(frame)

    for attempt in range(5):
        if attempt:
            time.sleep(0.05)

        if os.write(fd, report) != len(report):
            raise RuntimeError("Incomplete HID write")

        ack = get_ack(fd)

        if ack[1] == ord("O"):
            return

        if ack[1] != ord("F"):
            raise RuntimeError(
                f"Unexpected ACK: {ack.hex(' ')}"
            )

    raise TimeoutError("YS-Tech receiver busy")


def decode_report(report: bytes) -> bytes:
    if len(report) < 2 or report[0] != REPORT_ID:
        return b""

    size = report[1]

    if size > len(report) - 2:
        raise ValueError("Invalid input report length")

    return report[2:2 + size]

class PIStream:
    """Reassemble multiple and fragmented Airoha PI messages."""

    def __init__(self):
        self.pending = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        self.pending.extend(chunk)
        messages = []

        while len(self.pending) >= 10:
            if self.pending[:2] != b"PI":
                raise ValueError(
                    f"Unexpected PI header: "
                    f"{self.pending.hex(' ')}"
                )

            size = 10 + int.from_bytes(
                self.pending[8:10], "little"
            )

            if len(self.pending) < size:
                break

            messages.append(bytes(self.pending[:size]))
            del self.pending[:size]

        return messages
