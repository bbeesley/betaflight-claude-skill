#!/usr/bin/env python3
"""
fetch_logs.py - copy blackbox logs and the config as flown off a flight controller.

With --port the script talks to the flight controller over its serial port:
it saves `diff all` (the config the logs were flown with), reads the logs
from the onboard flash over MSP, splits them into one file per arming and
stores them in logs/<craft>/<date>/<time>/ with diff_all.txt beside them.
The quad keeps running: no reboot, no replug. Nothing else may hold the
port, so disconnect the Betaflight MCP server or the Configurator first.

Boards that log to an SD card cannot be read this way. For those, --msc sends
the CLI command `msc`, which reboots the board as a USB drive, and copies from
the drive; the board then needs a power cycle. Without --port the script
waits for such a drive (send `msc` yourself) and takes a saved diff with
--config.

Usage:
    python -m scripts.fetch_logs --port /dev/tty.usbmodem0x80000001
    python -m scripts.fetch_logs --port <port> --msc
    python -m scripts.fetch_logs --port <port> --diff-only --dest some/folder
    python -m scripts.fetch_logs --config my_diff.txt --dest some/folder --all --json

Standard library only. See references/blackbox-tuning.md, "Getting the logs".
"""

import argparse
import datetime
import filecmp
import json
import os
import platform
import select
import shutil
import string
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LOG_SUFFIXES = (".bbl", ".bfl")
WHOLE_FLASH = "btfl_all"
LOG_ROOT = "logs"
UNKNOWN_CRAFT = "unknown-craft"
CONFIG_NAME = "diff_all.txt"
LOG_START = b"H Product:Blackbox flight data recorder by Nicholas Sherlock"
MSP_DATAFLASH_SUMMARY, MSP_DATAFLASH_READ = 70, 71
MSP_FLASH_CHUNK = 4096
MSP_RETRIES = 8
MSP_JUMBO = 255


def mount_roots():
    system = platform.system()
    if system == "Darwin":
        return [Path("/Volumes")]
    if system == "Windows":
        return [Path(f"{letter}:\\") for letter in string.ascii_uppercase[3:]]
    user = os.environ.get("USER", "")
    return [Path("/media") / user, Path("/run/media") / user, Path("/media"), Path("/mnt")]


def candidate_volumes():
    if platform.system() == "Windows":
        return [p for p in mount_roots() if p.exists()]
    found = []
    for root in mount_roots():
        if root.is_dir():
            found.extend(p for p in sorted(root.iterdir()) if p.is_dir() and not p.is_symlink())
    return found


def logs_on(volume):
    """Blackbox logs at the top of a volume or in its LOGS folder."""
    logs = []
    try:
        folders = [volume] + [p for p in volume.iterdir() if p.is_dir() and p.name.lower() == "logs"]
        for folder in folders:
            logs.extend(p for p in folder.iterdir()
                        if p.is_file() and p.suffix.lower() in LOG_SUFFIXES and not p.name.startswith("."))
    except OSError:
        return []
    return sorted(logs)


def wait_for_volume(timeout):
    deadline = time.monotonic() + timeout
    while True:
        for volume in candidate_volumes():
            if logs_on(volume):
                return volume
        if time.monotonic() >= deadline:
            return None
        time.sleep(1.0)


def craft_name(logs):
    """Craft name from the header of the largest log, made safe for a folder name."""
    for src in sorted(logs, key=lambda p: p.stat().st_size, reverse=True):
        with open(src, "rb") as fh:
            head = fh.read(65536)
        for line in head.split(b"\n"):
            if line.startswith(b"H Craft name:"):
                name = line.split(b":", 1)[1].decode("ascii", "ignore").strip()
                safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name).strip("_")
                if safe:
                    return safe
    return UNKNOWN_CRAFT


def _already_fetched(src, size, library):
    if not library.is_dir():
        return None
    for old in library.rglob(f"*{src.suffix.lower()}"):
        if old.is_file() and old.stat().st_size == size and filecmp.cmp(src, old, shallow=False):
            return old
    return None


def copy_logs(logs, dest, include_whole_flash, library=None):
    """Copy logs into dest, skipping any already held somewhere under library."""
    numbered = [p for p in logs if not p.stem.lower().startswith(WHOLE_FLASH)]
    chosen = logs if include_whole_flash or not numbered else numbered
    rows = []
    for src in chosen:
        size = src.stat().st_size
        if size == 0:
            rows.append({"name": src.name, "bytes": 0, "status": "empty, skipped"})
            continue
        held = _already_fetched(src, size, library or dest)
        if held:
            rows.append({"name": src.name.lower(), "bytes": size, "path": str(held), "status": "already fetched"})
            continue
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / src.name.lower()
        if target.exists():
            stamp = datetime.datetime.now().strftime("%H%M%S")
            target = dest / f"{src.stem.lower()}_{stamp}{src.suffix.lower()}"
        shutil.copyfile(src, target)
        if target.stat().st_size != size:
            sys.exit(f"error: {target} is {target.stat().st_size} bytes, the drive has {size}; copy again")
        row = {"name": target.name, "bytes": size, "path": str(target), "status": "copied"}
        logged = datetime.datetime.fromtimestamp(src.stat().st_mtime)
        if logged.year >= 2020:
            row["logged_at"] = logged.isoformat(timespec="seconds")
        rows.append(row)
    return rows


def eject(volume):
    system = platform.system()
    if system == "Darwin":
        cmd = ["diskutil", "eject", str(volume)]
    elif system == "Linux":
        cmd = ["umount", str(volume)]
    else:
        return False, "eject the drive from the system tray"
    done = subprocess.run(cmd, capture_output=True, text=True)
    return done.returncode == 0, (done.stdout or done.stderr).strip()


def _open_port(port):
    try:
        import termios
    except ImportError:
        sys.exit("error: --port needs a POSIX serial port (macOS or Linux). On Windows save `diff all` "
                 "to a file, send `msc` yourself and pass the file with --config")
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[4] = attrs[5] = termios.B115200
    attrs[6][termios.VMIN] = attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def _xor(data):
    crc = 0
    for byte in data:
        crc ^= byte
    return crc


def take_msp_frame(buf, cmd):
    """Pop the reply to cmd from a bytearray of serial input; None if it is not all there yet."""
    while True:
        start = buf.find(b"$M")
        if start < 0:
            del buf[:max(len(buf) - 1, 0)]
            return None
        del buf[:start]
        if len(buf) < 6:
            return None
        size, head = buf[3], 5
        if size == MSP_JUMBO:
            if len(buf) < 7:
                return None
            size, head = int.from_bytes(buf[5:7], "little"), 7
        end = head + size
        if len(buf) < end + 1:
            return None
        ok = buf[2] == ord(">") and buf[4] == cmd and _xor(buf[3:end]) == buf[end]
        payload = bytes(buf[head:end])
        del buf[:end + 1]
        if ok:
            return payload


class Port:
    """Raw serial link to a flight controller (macOS and Linux)."""

    def __init__(self, path):
        self.path = path
        self.fd = _open_port(path)
        self.buf = bytearray()

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    def reopen(self, wait):
        self.close()
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(0.5)
            if os.path.exists(self.path):
                try:
                    self.fd, self.buf = _open_port(self.path), bytearray()
                    return
                except OSError:
                    continue
        sys.exit(f"error: {self.path} did not come back within {wait:.0f} s")

    def _fill(self, timeout):
        ready, _, _ = select.select([self.fd], [], [], timeout)
        data = os.read(self.fd, 65536) if ready else b""
        self.buf += data
        return len(data)

    def cli(self, command, quiet, limit):
        """Send one CLI line and return what comes back until the port goes quiet."""
        os.write(self.fd, command.encode("ascii") + b"\r\n")
        start = last = time.monotonic()
        while time.monotonic() - start < limit:
            if self._fill(0.1):
                last = time.monotonic()
            elif time.monotonic() - last >= quiet:
                break
        out, self.buf = bytes(self.buf), bytearray()
        return out

    def msp(self, cmd, payload=b"", timeout=3.0, accept=None):
        """One MSP request and its reply; replies that accept() turns down are dropped."""
        frame = bytes([len(payload), cmd]) + payload
        os.write(self.fd, b"$M<" + frame + bytes([_xor(frame)]))
        deadline = time.monotonic() + timeout
        while True:
            reply = take_msp_frame(self.buf, cmd)
            if reply is not None and (accept is None or accept(reply)):
                return reply
            if reply is not None:
                continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"no reply to MSP command {cmd}")
            self._fill(0.2)


def capture_diff(link, then):
    """Read `diff all` over the CLI, then send one last command (`msc` or `exit noreboot`)."""
    link.cli("#", 0.5, 5.0)
    raw = link.cli("diff all", 1.0, 60.0)
    link.cli(then, 0.5, 2.0)
    text = clean_diff(raw)
    if text is None:
        sys.exit(f"error: {link.path} did not return a complete `diff all` ({len(raw)} bytes). Is another "
                 "program holding the port? Disconnect the Betaflight MCP server or the Configurator first")
    return text


def clean_diff(raw):
    """CLI output of `diff all` without the echoed command and prompt; None if incomplete."""
    lines = raw.decode("ascii", "replace").replace("\r", "").split("\n")
    while lines and lines[0].strip() in ("", "diff all", "# diff all"):
        lines.pop(0)
    while lines and lines[-1].strip() in ("", "#"):
        lines.pop()
    text = "\n".join(lines) + "\n"
    return text if "# version" in text and "\nsave\n" in text else None


def read_flash(link, length=None, progress=None):
    """Bytes stored on the onboard flash, read over MSP. None when the board has no flash."""
    summary = None
    for _ in range(3):
        try:
            summary = link.msp(MSP_DATAFLASH_SUMMARY, timeout=2.0)
            break
        except (TimeoutError, OSError):
            link.reopen(20.0)
    if summary is None:
        sys.exit(f"error: {link.path} does not answer MSP. Is another program holding the port?")
    flags, _, total, used = struct.unpack("<BIII", summary[:13])
    if not flags & 2 or total == 0:
        return None
    want = used if length is None else min(length, total)
    data = bytearray()
    while len(data) < want:
        at = len(data)
        ask = struct.pack("<IHB", at, min(MSP_FLASH_CHUNK, want - at), 0)
        reply = None
        for _ in range(MSP_RETRIES):
            try:
                reply = link.msp(MSP_DATAFLASH_READ, ask, timeout=0.6,
                                 accept=lambda r: len(r) >= 7 and int.from_bytes(r[:4], "little") == at)
                break
            except TimeoutError:
                continue
        if reply is None:
            sys.exit(f"error: the flight controller stopped answering at byte {at}; nothing was saved")
        _, size, packing = struct.unpack("<IHB", reply[:7])
        if packing != 0 or size == 0 or len(reply) < 7 + size:
            sys.exit(f"error: unexpected flash read reply at byte {at}; nothing was saved")
        data += reply[7:7 + size]
        if progress:
            progress(len(data), want)
    return bytes(data[:want])


def split_logs(dump):
    """Cut a flash dump into one piece per arming, at each blackbox header."""
    starts, at = [], dump.find(LOG_START)
    while at >= 0:
        starts.append(at)
        at = dump.find(LOG_START, at + 1)
    if not starts:
        return [dump] if dump.strip(b"\xff") else []
    starts[0] = 0
    return [dump[a:b] for a, b in zip(starts, starts[1:] + [len(dump)])]


def stage_flash(dump, folder, include_whole_flash):
    """Write the pieces of a flash dump as btfl_NNN.bbl files, named as the USB drive names them."""
    pieces = [(f"btfl_{i:03d}.bbl", piece) for i, piece in enumerate(split_logs(dump), start=1)]
    if include_whole_flash:
        pieces.append((f"{WHOLE_FLASH}.bbl", dump))
    for name, piece in pieces:
        (folder / name).write_bytes(piece)
        os.utime(folder / name, (0, 0))
    return logs_on(folder)


def _show_progress(done, total):
    step = max(total // 10, 1)
    if done == total or done // step != (done - MSP_FLASH_CHUNK) // step:
        print(f"   read {done / 1e6:.1f} of {total / 1e6:.1f} MB", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="Copy blackbox logs and the config as flown off a flight controller")
    ap.add_argument("--port", help="serial port of the flight controller: save `diff all` and read the logs "
                                   "over it, with no reboot")
    ap.add_argument("--msc", action="store_true",
                    help="with --port: switch the quad to USB drive mode (CLI `msc`) and copy from the drive; "
                         "for boards that log to an SD card. The quad then needs a power cycle")
    ap.add_argument("--config", help="a `diff all` already saved to a file, to store beside the logs")
    ap.add_argument("--diff-only", action="store_true",
                    help="with --port: save `diff all` (to --dest, else print it) and nothing else")
    ap.add_argument("--dest", help="folder to copy into (default: logs/<craft>/<date>/<time> in the current folder)")
    ap.add_argument("--craft", help="craft folder name (default: the craft name in the log header)")
    ap.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for the drive (default 60)")
    ap.add_argument("--all", action="store_true", help=f"also copy {WHOLE_FLASH}.bbl, the whole flash in one file")
    ap.add_argument("--no-eject", action="store_true", help="leave the drive mounted")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if (args.diff_only or args.msc) and not args.port:
        sys.exit("error: --diff-only and --msc need --port")

    config = Path(args.config).read_text() if args.config else None
    volume = staging = None
    if args.port:
        link = Port(args.port)
        try:
            config = capture_diff(link, "msc" if args.msc else "exit noreboot")
            if args.diff_only:
                dump = b""
            elif not args.msc:
                time.sleep(1.0)
                dump = read_flash(link, progress=None if args.json else _show_progress)
        finally:
            link.close()
    if args.diff_only:
        if not args.dest:
            sys.stdout.write(config)
            return
        Path(args.dest).mkdir(parents=True, exist_ok=True)
        (Path(args.dest) / CONFIG_NAME).write_text(config)
        print(f"Saved {Path(args.dest) / CONFIG_NAME}")
        return

    if args.port and not args.msc:
        if dump is None:
            sys.exit("error: this board has no onboard flash to read over serial (it may log to an SD card). "
                     "Run again with --msc")
        staging = tempfile.TemporaryDirectory()
        logs = stage_flash(dump, Path(staging.name), args.all)
        if not logs:
            print(json.dumps({"source": args.port, "dest": None, "logs": [], "config": None,
                              "needs_power_cycle": False}, indent=2) if args.json else "The flash holds no logs.")
            return
    else:
        volume = wait_for_volume(args.timeout)
        if volume is None:
            sys.exit(f"error: no drive holding blackbox logs appeared within {args.timeout:.0f} s. Send the "
                     "CLI command `msc` first; if the drive never appears, the flash is empty or the "
                     "firmware was built without mass storage support")
        logs = logs_on(volume)
    library = None
    if args.dest:
        dest = Path(args.dest)
    else:
        now = datetime.datetime.now()
        library = Path.cwd() / LOG_ROOT / (args.craft or craft_name(logs))
        dest = library / f"{now:%Y-%m-%d}" / f"{now:%H%M%S}"
    rows = copy_logs(logs, dest, args.all, library)
    saved_config = None
    if config and any(row["status"] == "copied" for row in rows):
        saved_config = dest / CONFIG_NAME
        saved_config.write_text(config)
    ejected, note = (False, "left mounted") if args.no_eject or not volume else eject(volume)
    if args.json:
        print(json.dumps({"source": str(volume) if volume else args.port, "dest": str(dest), "logs": rows,
                          "config": str(saved_config) if saved_config else None,
                          "needs_power_cycle": bool(volume)}, indent=2))
        return
    print(f"Source: {volume or args.port}")
    if saved_config:
        print(f"Config as flown (diff all): {saved_config}")
    elif not config:
        print("No config saved beside the logs: pass --port or --config to store `diff all` with them.")
    for row in rows:
        when = f"  logged {row['logged_at']}" if "logged_at" in row else ""
        print(f"   {row['name']:24s} {row['bytes'] / 1e6:7.2f} MB  {row['status']}{when}")
    if any(row["status"] == "copied" for row in rows):
        print(f"Copied to: {dest}")
    else:
        print("Nothing new to copy.")
    for row in rows:
        if row["status"] == "already fetched":
            print(f"   {row['name']} is already at {row['path']}")
    if not volume:
        print("Read over serial: the quad is still running normally. The logs are still on its flash.")
        return
    print("Drive ejected (the system may mount it again; that is harmless)." if ejected
          else f"Drive not ejected: {note}")
    print("The flight controller stays in drive mode until it is power cycled: unplug USB (and the"
          "\nbattery), plug in again, then reconnect. The logs are still on its flash.")


if __name__ == "__main__":
    main()
