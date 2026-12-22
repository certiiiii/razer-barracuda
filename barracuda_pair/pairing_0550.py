
"""Experimental pairing support for the YS-Tech 1532:0550 receiver."""
from collections import deque
import argparse
import sys
from pathlib import Path

from . import ystech
from .control import control_lock
from .pairing import (
    HidrawTransport,
    PairingSession,
    PairingError,
    CMD_GET_MODE,
    CMD_STATUS,
    run,
)

VID_PID = "0003:00001532:00000550"


def find_adapter():
    devices = []

    for path in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        try:
            device = (path / "device").resolve()
            props = (device / "uevent").read_text().splitlines()

            if f"HID_ID={VID_PID}" not in props:
                continue

            interface = (
                device.parent / "bInterfaceNumber"
            ).read_text().strip()

            if interface == "03":
                devices.append(Path("/dev") / path.name)

        except OSError:
            continue

    if len(devices) != 1:
        raise PairingError(
            f"Expected one 0550 adapter, found {len(devices)}"
        )

    return devices[0]


class YSTechTransport(HidrawTransport):
    """Translate existing pairing reports to YS-Tech framing."""
    def __init__(self, path):
        super().__init__(path)
        self.stream = ystech.PIStream()
        self.rx_queue = deque()

    def write(self, report):
        if len(report) != 64 or report[:2] != b"\x01\x80":
            raise PairingError("Unexpected outgoing report")

        size = report[2]

        if size > 59:
            raise PairingError("YS-Tech payload too large")

        frame = report[3:3 + size]

        print("TX:", frame.hex(" "))

        try:
            ystech.send_frame(self.fd, frame)
        except RuntimeError as exc:
            raise PairingError(str(exc)) from exc

        print("USB ACK: OK")

    def read(self, timeout):
        report = super().read(timeout)

        if report is None:
            return None

        print("RX:", report.hex(" "))

        if report[0] != 0x02:
            return None

        try:
            chunk = ystech.decode_report(report)
        except ValueError as exc:
            raise PairingError(str(exc)) from exc

        if not chunk:
            return None

    def read(self, timeout):
        if self.rx_queue:
            return self.rx_queue.popleft()

        report = super().read(timeout)

        if report is None:
            return None

        print("RX:", report.hex(" "))

        if report[0] != 0x02:
            return None

        try:
            chunk = ystech.decode_report(report)
            messages = self.stream.feed(chunk)

        except ValueError as exc:
            raise PairingError(str(exc)) from exc

        for message in messages:
            print("PI:", message.hex(" "))

            for offset in range(0, len(message), 61):
                part = message[offset:offset + 61]

                normalized = (
                    bytes([0x01, 0x80, len(part)])
                    + part.ljust(61, b"\0")
                )

                self.rx_queue.append(normalized)

        if self.rx_queue:
            return self.rx_queue.popleft()

        return None

        # Normalize the input for the existing Reassembler.
        return bytes([0x01, 0x80, len(chunk)]) + chunk


class YSTechSession(PairingSession):

    def handshake(self):
        # The Macronix handshake is not required on YS-Tech.
        print("YS-Tech receiver: handshake skipped")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--timeout", type=float, default=15)
    args = parser.parse_args()

    transport = None

    try:
        device = find_adapter()
        print(f"Adapter: {device}")

        with control_lock():
            transport = YSTechTransport(device)
            session = YSTechSession(transport)

            if args.scan:
                return run(
                    session,
                    scan_only=True,
                    address=None,
                    timeout=args.timeout,
                )

            session.handshake()

            print("Reading adapter mode...")
            mode = session.link_command(
                CMD_GET_MODE, reply=True
            )
            print("MODE:", mode.hex(" "))

            if mode != b"\x00":
                raise PairingError("Adapter is not in local mode")

            print("Reading connection status...")
            status = session.link_command(
                CMD_STATUS, reply=True
            )
            print("STATUS:", status.hex(" "))

            print("Probe successful")
            return 0

    except (PairingError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    finally:
        if transport is not None:
            transport.close()


if __name__ == "__main__":
    raise SystemExit(main())

