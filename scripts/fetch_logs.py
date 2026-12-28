#!/usr/bin/env python3
"""
fetch_logs.py - copy blackbox logs off a flight controller in USB drive mode.

The CLI command `msc` reboots a flight controller as a USB drive. With --port
this script reads `diff all` over the serial port first (the config the logs
were flown with), sends `msc`, waits for the drive, copies the logs it does
not already hold into logs/<craft>/<date>/<time>/ with diff_all.txt beside
them, and ejects the drive. Nothing else may hold the port: disconnect the
Betaflight MCP server or the Configurator first. Without --port, send `msc`
yourself and pass a saved diff with --config.

Usage:
    python -m scripts.fetch_logs --port /dev/tty.usbmodem0x80000001
    python -m scripts.fetch_logs --config my_diff.txt
    python -m scripts.fetch_logs --port <port> --diff-only --dest some/folder
    python -m scripts.fetch_logs --dest some/folder --timeout 90 --all --no-eject --json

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
import subprocess
import sys
import time
from pathlib import Path

LOG_SUFFIXES = (".bbl", ".bfl")
WHOLE_FLASH = "btfl_all"
LOG_ROOT = "logs"
UNKNOWN_CRAFT = "unknown-craft"
CONFIG_NAME = "diff_all.txt"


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


def _read_until_quiet(fd, quiet, limit):
    chunks, start = [], time.monotonic()
    last = start
    while time.monotonic() - start < limit:
        ready, _, _ = select.select([fd], [], [], 0.1)
        data = os.read(fd, 65536) if ready else b""
        if data:
            chunks.append(data)
            last = time.monotonic()
        elif time.monotonic() - last >= quiet:
            break
    return b"".join(chunks)


def capture_diff(port, then):
    """Read `diff all` over the CLI, then send one last command (`msc` or `exit noreboot`)."""
    fd = _open_port(port)
    try:
        os.write(fd, b"#\r\n")
        _read_until_quiet(fd, 0.5, 5.0)
        os.write(fd, b"diff all\r\n")
        raw = _read_until_quiet(fd, 1.0, 60.0)
        os.write(fd, then.encode("ascii") + b"\r\n")
        time.sleep(0.5)
    finally:
        os.close(fd)
    text = clean_diff(raw)
    if text is None:
        sys.exit(f"error: {port} did not return a complete `diff all` ({len(raw)} bytes). Is another "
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


def main():
    ap = argparse.ArgumentParser(description="Copy blackbox logs from a flight controller in USB drive mode")
    ap.add_argument("--port", help="serial port of the flight controller: save `diff all`, then send `msc`")
    ap.add_argument("--config", help="a `diff all` already saved to a file, to store beside the logs")
    ap.add_argument("--diff-only", action="store_true",
                    help="with --port: save `diff all` (to --dest, else print it) and leave the quad running")
    ap.add_argument("--dest", help="folder to copy into (default: logs/<craft>/<date>/<time> in the current folder)")
    ap.add_argument("--craft", help="craft folder name (default: the craft name in the log header)")
    ap.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for the drive (default 60)")
    ap.add_argument("--all", action="store_true", help=f"also copy {WHOLE_FLASH}.bbl, the whole flash in one file")
    ap.add_argument("--no-eject", action="store_true", help="leave the drive mounted")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    config = Path(args.config).read_text() if args.config else None
    if args.diff_only:
        if not args.port:
            sys.exit("error: --diff-only needs --port")
        config = capture_diff(args.port, "exit noreboot")
        if not args.dest:
            sys.stdout.write(config)
            return
        Path(args.dest).mkdir(parents=True, exist_ok=True)
        (Path(args.dest) / CONFIG_NAME).write_text(config)
        print(f"Saved {Path(args.dest) / CONFIG_NAME}")
        return
    if args.port:
        config = capture_diff(args.port, "msc")

    volume = wait_for_volume(args.timeout)
    if volume is None:
        sys.exit(f"error: no drive holding blackbox logs appeared within {args.timeout:.0f} s. Send the CLI "
                 "command `msc` first; if the drive never appears, the flash is empty or the firmware "
                 "was built without mass storage support")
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
    ejected, note = (False, "left mounted") if args.no_eject else eject(volume)
    if args.json:
        print(json.dumps({"volume": str(volume), "dest": str(dest), "logs": rows,
                          "config": str(saved_config) if saved_config else None,
                          "ejected": ejected, "eject_note": note}, indent=2))
        return
    print(f"Drive: {volume}")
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
    print("Drive ejected (the system may mount it again; that is harmless)." if ejected
          else f"Drive not ejected: {note}")
    print("The flight controller stays in drive mode until it is power cycled: unplug USB (and the"
          "\nbattery), plug in again, then reconnect. The logs are still on its flash.")


if __name__ == "__main__":
    main()
