#!/usr/bin/env python3
"""Capture a live NMEA stream from a TCP server into the common line format.

Each output line is `<rx_epoch_ms>\t<raw line>`, the format of `<id>.nmea.zst` before compression.
The script uses only the standard library, so it runs on any machine with Python 3.8 or newer.

Usage:
  python3 capture-stream.py --host HOST --port PORT --out capture --hours 3

Output:
  capture.nmea           the lines, with the receive time of each line
  capture.capture.json   start and end time, line count, reconnects and gaps

The script reconnects after a dropped connection or after `--idle-timeout` seconds without data.
It drops a partial line at a disconnect, and it records each gap in the report.
Stop it early with Ctrl-C. The files stay valid.
"""

from __future__ import annotations

import argparse
import json
import signal
import socket
import sys
import time
from pathlib import Path

RECONNECT_DELAYS = (1, 2, 5, 10, 30)
FLUSH_SECONDS = 1.0


def epoch_ms() -> int:
    return time.time_ns() // 1_000_000


def iso(milliseconds: int) -> str:
    seconds, rest = divmod(milliseconds, 1000)
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds)) + f".{rest:03d}Z"


class Capture:
    def __init__(self, host: str, port: int, out: Path, deadline_ms: int, idle_timeout: float) -> None:
        self.host, self.port = host, port
        self.out = out
        self.deadline_ms = deadline_ms
        self.idle_timeout = idle_timeout
        self.lines = 0
        self.bytes = 0
        self.connections = 0
        self.gaps: list[dict] = []
        self.stop = False
        self.start_ms = epoch_ms()

    def run(self) -> None:
        with self.out.open("wb") as sink:
            attempt = 0
            lost_at: int | None = None
            while not self.stop and epoch_ms() < self.deadline_ms:
                try:
                    stream = socket.create_connection((self.host, self.port), timeout=10)
                except OSError as error:
                    lost_at = lost_at or epoch_ms()
                    delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
                    attempt += 1
                    print(f"connect failed ({error}); retry in {delay} s", file=sys.stderr)
                    time.sleep(delay)
                    continue
                attempt = 0
                self.connections += 1
                if lost_at is not None:
                    self.gaps.append({"from": iso(lost_at), "to": iso(epoch_ms())})
                    lost_at = None
                lost_at = self.read(stream, sink)
            sink.flush()

    def read(self, stream: socket.socket, sink) -> int | None:
        """Read until the connection ends. Return the time the data stopped, or None at the deadline."""
        stream.settimeout(self.idle_timeout)
        stream.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        pending = b""
        last_flush = time.monotonic()
        try:
            while not self.stop and epoch_ms() < self.deadline_ms:
                chunk = stream.recv(65536)
                if not chunk:
                    return epoch_ms()
                received = epoch_ms()
                self.bytes += len(chunk)
                pending += chunk
                *complete, pending = pending.split(b"\n")
                for line in complete:
                    line = line.rstrip(b"\r")
                    if line:
                        sink.write(b"%d\t%s\n" % (received, line))
                        self.lines += 1
                if time.monotonic() - last_flush >= FLUSH_SECONDS:
                    sink.flush()
                    last_flush = time.monotonic()
        except OSError as error:
            print(f"read failed ({error})", file=sys.stderr)
            return epoch_ms()
        finally:
            stream.close()
        return None

    def report(self) -> dict:
        end_ms = epoch_ms()
        return {
            "host": self.host,
            "port": self.port,
            "start": iso(self.start_ms),
            "end": iso(end_ms),
            "lines": self.lines,
            "bytes_received": self.bytes,
            "connections": self.connections,
            "gaps": self.gaps,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument(
        "--out", required=True, help="Output prefix. The script writes <prefix>.nmea and <prefix>.capture.json."
    )
    parser.add_argument("--hours", type=float, default=3.0, help="How long to capture (default 3).")
    parser.add_argument("--idle-timeout", type=float, default=60.0, help="Seconds without data before a reconnect.")
    args = parser.parse_args()

    out = Path(f"{args.out}.nmea")
    capture = Capture(args.host, args.port, out, epoch_ms() + int(args.hours * 3_600_000), args.idle_timeout)

    def request_stop(*_: object) -> None:
        capture.stop = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    capture.run()
    report = capture.report()
    Path(f"{args.out}.capture.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
