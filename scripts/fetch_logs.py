#!/usr/bin/env python3
"""
fetch_logs.py - copy blackbox logs off a flight controller in USB drive mode.

The flight controller must first be put into mass storage mode: send the CLI
command `msc` (through the Betaflight MCP `cli_exec` tool or the Configurator
CLI tab). It reboots and appears as a USB drive. This script waits for that
drive, copies the logs it does not already hold into
logs/<craft>/<date>/<time>/ and ejects the drive.

Usage:
    python -m scripts.fetch_logs
    python -m scripts.fetch_logs --dest some/folder --timeout 90
    python -m scripts.fetch_logs --all --no-eject --json

Standard library only. See references/blackbox-tuning.md, "Getting the logs".
"""

import argparse
import datetime
import filecmp
import json
import os
import platform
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


def main():
    ap = argparse.ArgumentParser(description="Copy blackbox logs from a flight controller in USB drive mode")
    ap.add_argument("--dest", help="folder to copy into (default: logs/<craft>/<date>/<time> in the current folder)")
    ap.add_argument("--craft", help="craft folder name (default: the craft name in the log header)")
    ap.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for the drive (default 60)")
    ap.add_argument("--all", action="store_true", help=f"also copy {WHOLE_FLASH}.bbl, the whole flash in one file")
    ap.add_argument("--no-eject", action="store_true", help="leave the drive mounted")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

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
    ejected, note = (False, "left mounted") if args.no_eject else eject(volume)
    if args.json:
        print(json.dumps({"volume": str(volume), "dest": str(dest), "logs": rows,
                          "ejected": ejected, "eject_note": note}, indent=2))
        return
    print(f"Drive: {volume}")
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
