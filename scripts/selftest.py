#!/usr/bin/env python3
"""Lightweight smoke test for the bundled scripts — stdlib only, no numpy/pandas.

Run from the skill root:  python -m scripts.selftest

Runs on the standard library alone: the checks that need `betaflight_chirp_core`
or numpy/pandas/scipy SKIP cleanly when those are absent, so a fresh clone still
passes. On Python < 3.10 it stops early with an explicit message instead of a
bare ModuleNotFoundError (the core cannot be installed on 3.9 at all).

Always tests parse_diff + validate_config against the committed fixture
(evals/sample_diff.txt). If any *.bbl logs are present in scripts/test/, it also
header-parses them as a blackbox-decoder regression check. Those logs are large
binaries kept out of git on purpose (see scripts/test/README.md): the test SKIPs
them gracefully when absent, so a fresh clone still passes.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _core_import import core_available, require_python  # noqa: E402

require_python()  # explicit message instead of a SyntaxError from the imports below

from scripts import parse_diff, validate_config  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIFF = ROOT / "evals" / "sample_diff.txt"
BBL_DIR = ROOT / "scripts" / "test"


def _check(label: str, cond: bool, detail: str = "") -> bool:
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {label}{f' — {detail}' if detail else ''}")
    return cond


def test_parse_diff() -> bool:
    print("parse_diff + validate_config (evals/sample_diff.txt)")
    if not SAMPLE_DIFF.exists():
        return _check("fixture present", False, f"missing {SAMPLE_DIFF}")
    parsed = parse_diff.parse(SAMPLE_DIFF.read_text(encoding="utf-8"))
    ok = True
    ok &= _check("version parsed", parsed.get("version") == "4.5.1", parsed.get("version"))
    ok &= _check("target parsed", parsed.get("target") == "SPEEDYBEEF7V3", parsed.get("target"))
    ok &= _check("features parsed", "RX_SERIAL" in parsed.get("features", []))
    errors, warnings, info = validate_config.validate(parsed)
    ok &= _check(
        "validate returns 3 lists",
        all(isinstance(x, list) for x in (errors, warnings, info)),
    )
    return ok


def test_blackbox_headers() -> bool:
    print("blackbox decoder — header parse (scripts/test/*.bbl)")
    logs = sorted(BBL_DIR.glob("*.bbl")) if BBL_DIR.exists() else []
    if not logs:
        print("  [SKIP] no local .bbl fixtures (see scripts/test/README.md)")
        return True
    if not core_available():
        print("  [SKIP] betaflight_chirp_core not installed (pip install -r requirements.txt)")
        return True
    from scripts import analyze_blackbox as ab  # imports the core — keep it lazy

    ok = True
    for log in logs:
        result = ab.analyze(log, decode=False, want_stats=False, session_sel=None)
        sessions = result.get("sessions", [])
        fw = sessions[0].get("sys_config", {}).get("Firmware revision", "") if sessions else ""
        ok &= _check(
            log.name,
            result.get("session_count", 0) >= 1 and "Betaflight" in fw,
            fw or result.get("error", "no session"),
        )
    return ok


def test_chirp() -> bool:
    print("chirp_analysis — FRF pipeline (scripts/test/btfl_chirp.bbl)")
    try:
        import numpy, pandas, scipy  # noqa: F401  (heavy deps; skip cleanly if absent)
    except ImportError:
        print("  [SKIP] numpy/pandas/scipy not installed")
        return True
    if not core_available():
        print("  [SKIP] betaflight_chirp_core not installed (pip install -r requirements.txt)")
        return True
    log = BBL_DIR / "btfl_chirp.bbl"
    if not log.exists():
        print("  [SKIP] no chirp fixture (scripts/test/btfl_chirp.bbl)")
        return True
    from betaflight_chirp_core import decode
    from betaflight_chirp_core.analysis import chirp

    df, fs, _ = decode(log.read_bytes())
    results, _tmap, _noise, _spectro = chirp.analyse(df, fs, chirp.DEFAULT_INPUT_COL)
    ok = _check("axes analysed", len(results) >= 1, f"{len(results)} axes")
    ok &= _check(
        "phase margin read",
        any(a.get("phase_margin_deg") is not None for a in results.values()),
    )
    return ok


def test_analysers_smoke() -> bool:
    """spectral_analysis + step_response on a synthetic signal (no .bbl needed).

    Builds an in-memory decoded DataFrame with a known 220 Hz tone on the gyro
    and a square-wave setpoint, then runs each analyser's `analyse()` directly.
    Exercises the shared bbs helpers (sample rate, activity mask) and the DSP.
    """
    print("spectral_analysis + step_response — synthetic-signal smoke")
    try:
        import numpy as np
        import pandas as pd
        import scipy  # noqa: F401
    except ImportError:
        print("  [SKIP] numpy/pandas/scipy not installed")
        return True
    if not core_available():
        print("  [SKIP] betaflight_chirp_core not installed (pip install -r requirements.txt)")
        return True

    from betaflight_chirp_core import signal
    from betaflight_chirp_core.analysis import spectral, step

    fs, n, f_tone = 2000.0, 8000, 220.0
    t = np.arange(n) / fs
    rng = np.random.default_rng(0)
    tone = lambda ph: 50 * np.sin(2 * np.pi * f_tone * t + ph) + rng.normal(0, 5, n)
    setp = 200.0 * np.sign(np.sin(2 * np.pi * 3.0 * t))  # 3 Hz square -> step inputs
    df = pd.DataFrame({
        "time": (t * 1e6).astype(np.int64),
        "gyroADC[0]": tone(0.0), "gyroADC[1]": tone(1.0), "gyroADC[2]": tone(2.0),
        "axisD[0]": tone(0.0) / 3, "axisD[1]": tone(1.0) / 3, "axisD[2]": tone(2.0) / 3,
        "setpoint[0]": setp, "setpoint[1]": setp, "setpoint[2]": setp,
        "rcCommand[3]": np.full(n, 1500),
    })

    ok = _check("synthetic sample rate ~2000 Hz", round(signal.sample_rate(df)) == 2000)

    spec = spectral.analyse(df, signal.sample_rate(df), "gyro", ["roll"])
    peaks = [p["freq_hz"] for p in spec.get("roll", {}).get("peaks", [])]
    ok &= _check("spectral finds the 220 Hz tone",
                 any(abs(f - f_tone) < 10 for f in peaks),
                 f"peaks={[round(f) for f in peaks]}")

    step_res = step.analyse(df, signal.sample_rate(df), ["roll"])
    ok &= _check("step_response returns the roll axis", "roll" in step_res)
    return ok


def _synthetic_flight():
    """Simulated PID loop on roll and pitch with a 30 Hz shake added above 75% throttle."""
    import numpy as np
    from scipy import signal as sps

    fs, seconds = 1000.0, 60
    n = int(fs * seconds)
    t = np.arange(n) / fs
    rng = np.random.default_rng(1)
    throttle = np.select([t < 20, t < 30, t < 40, t < 52], [25.0, 45.0, 65.0, 90.0], 5.0)
    stick = sps.sosfilt(sps.butter(2, 40.0, fs=fs, output="sos"), rng.normal(0, 1, n)) * 900
    stick[(t < 10) | (t >= 20)] = 0.0
    kp, ki, kd, b, tau = 50.0, 100.0, 0.64, 2.0, 0.02
    shake = np.where(throttle > 75, 4000.0 * np.sin(2 * np.pi * 30.0 * t), 0.0)
    cols = {"time": t * 1e6, "setpoint[2]": np.zeros(n), "setpoint[3]": throttle * 10.0,
            "gyroADC[2]": rng.normal(0, 0.02, n), "vbatLatest": np.full(n, 780.0)}
    for axis in range(2):
        w = uf = integ = prev = 0.0
        gyro, p, i, d = (np.zeros(n) for _ in range(4))
        push = rng.normal(0, 300.0, n) + shake
        for k in range(n):
            meas = w + rng.normal(0, 0.02)
            err = stick[k] - meas
            integ += ki * err / fs
            p[k], i[k], d[k], gyro[k] = kp * err, integ, -kd * (meas - prev) * fs, meas
            prev = meas
            uf += (p[k] + i[k] + d[k] - uf) / (tau * fs)
            w += (b * uf + push[k]) / fs
        cols.update({f"gyroADC[{axis}]": gyro, f"setpoint[{axis}]": stick.copy(),
                     f"axisP[{axis}]": p, f"axisI[{axis}]": i, f"axisD[{axis}]": d})
    for m in range(4):
        cols[f"motor[{m}]"] = 158 + (2047 - 158) * throttle / 100.0 + rng.normal(0, 2.0, n)
    sc = {"firmwareType": "betaflight", "firmwareVersion": "2026.6.2", "Firmware revision": "synthetic",
          "gyroScale": np.pi / 180.0 / 1e6, "motorOutput": [158, 2047], "vbatref": 800,
          "tpa_rate": 65, "tpa_breakpoint": 1350, "tpa_mode": 1, "rollPID": [45, 80, 30]}
    return sc, cols, abs(kp + 1j * (2 * np.pi * 10.0 * kd - ki / (2 * np.pi * 10.0)))


def test_fetch_logs() -> bool:
    print("fetch_logs: copy from a stand-in drive")
    import tempfile
    from scripts import fetch_logs

    with tempfile.TemporaryDirectory() as tmp:
        drive, dest = Path(tmp) / "BETAFLT", Path(tmp) / "out"
        drive.mkdir()
        header = b"H Product:Blackbox flight data recorder\nH Craft name:test quad/1\n"
        for name, size in (("BTFL_001.BBL", 0), ("btfl_002.bbl", 4096), ("btfl_all.bbl", 4096), ("padding.txt", 9)):
            (drive / name).write_bytes((header + b"x" * size)[:size])
        logs = fetch_logs.logs_on(drive)
        ok = _check("finds the logs and ignores other files", len(logs) == 3, str([p.name for p in logs]))
        craft = fetch_logs.craft_name(logs)
        ok &= _check("reads the craft name as a safe folder name", craft == "test_quad_1", craft)
        rows = fetch_logs.copy_logs(logs, dest / "first", include_whole_flash=False, library=dest)
        copied = [r["name"] for r in rows if r["status"] == "copied"]
        ok &= _check("copies numbered logs, skips empty and whole-flash files", copied == ["btfl_002.bbl"], str(copied))
        again = fetch_logs.copy_logs(logs, dest / "second", include_whole_flash=False, library=dest)
        ok &= _check("does not copy a log it already holds",
                     not [r for r in again if r["status"] == "copied"] and not (dest / "second").exists())
    raw = b"# diff all\r\n\r\n# version\r\n# Betaflight / X\r\nset tpa_rate = 35\r\n\r\n# save configuration\r\nsave\r\n# "
    cleaned = fetch_logs.clean_diff(raw) or ""
    ok &= _check("cleans a captured diff all",
                 cleaned.startswith("# version\n") and cleaned.endswith("save\n") and "\r" not in cleaned)
    ok &= _check("rejects a diff cut short", fetch_logs.clean_diff(raw[:40]) is None)
    return ok


def fake_flight_controller(master: int, flash: bytes, diff: bytes, stop, drop_every: int = 4) -> None:
    """Answer the CLI and the MSP flash commands on a pty, losing every Nth flash reply."""
    import os
    import select
    import struct
    from scripts.fetch_logs import _xor

    def send(data: bytes) -> None:
        while data:
            data = data[os.write(master, data):]

    buf, in_cli, reads = bytearray(), False, 0
    while not stop.is_set():
        if not select.select([master], [], [], 0.05)[0]:
            continue
        try:
            buf += os.read(master, 4096)
        except OSError:
            return
        while buf:
            if in_cli:
                if b"\n" not in buf:
                    break
                line, _, rest = bytes(buf).partition(b"\n")
                buf[:] = rest
                word = line.strip()
                in_cli = not word.startswith(b"exit")
                send(b"diff all\r\n" + diff + b"\r\n# " if word == b"diff all" else b"\r\n# ")
            elif buf[:1] == b"#":
                in_cli = True
                del buf[:1]
            elif buf[:3] == b"$M<":
                if len(buf) < 6 or len(buf) < 6 + buf[3]:
                    break
                size, cmd = buf[3], buf[4]
                payload = bytes(buf[5:5 + size])
                del buf[:6 + size]
                if cmd == 70:
                    body = struct.pack("<BIII", 3, 128, 8 << 20, len(flash))
                elif cmd == 71:
                    at, want, _ = struct.unpack("<IHB", payload)
                    chunk = flash[at:at + min(want, 4096)]
                    body = struct.pack("<IHB", at, len(chunk), 0) + chunk
                    reads += 1
                    if reads % drop_every == 0:
                        continue
                else:
                    continue
                head = bytes([len(body), cmd]) if len(body) < 255 else bytes([255, cmd]) + struct.pack("<H", len(body))
                send(b"$M>" + head + body + bytes([_xor(head + body)]))
            elif buf[:1] in (b"$", b"\r", b"\n") and len(buf) < 3:
                break
            else:
                del buf[:1]


def test_fetch_serial() -> bool:
    print("fetch_logs: read the flash over a stand-in serial port")
    import os
    import tempfile
    import threading
    from scripts import fetch_logs

    start = fetch_logs.LOG_START + b"\nH Craft name:test quad\n"
    armings = [start + bytes(range(256)) * 20, start + b"$M>\xff" * 3000, start + b"\x00" * 700]
    flash = b"".join(armings)
    ok = _check("splits a flash dump at each log header", fetch_logs.split_logs(flash) == armings)
    ok &= _check("an erased flash holds no logs", fetch_logs.split_logs(b"\xff" * 4096) == [])

    body = bytes([7, 0, 0, 0]) + b"x" * 4100
    head = bytes([255, 71]) + len(body).to_bytes(2, "little")
    frame = b"junk$M>" + head + body + bytes([fetch_logs._xor(head + body)])
    part = bytearray(frame[:2000])
    ok &= _check("waits for the rest of a large reply", fetch_logs.take_msp_frame(part, 71) is None)
    part += frame[2000:]
    ok &= _check("reads a large reply", fetch_logs.take_msp_frame(part, 71) == body and not part)

    try:
        import pty
        import termios  # noqa: F401
    except ImportError:
        print("  [SKIP] serial read: no pty on this system")
        return ok
    diff = b"# version\r\n# Betaflight / X\r\nset tpa_rate = 35\r\n\r\n# save configuration\r\nsave"
    master, slave = pty.openpty()
    stop = threading.Event()
    board = threading.Thread(target=fake_flight_controller, args=(master, flash, diff, stop), daemon=True)
    board.start()
    link = fetch_logs.Port(os.ttyname(slave))
    try:
        config = fetch_logs.capture_diff(link, "exit noreboot")
        dump = fetch_logs.read_flash(link)
    finally:
        link.close()
        stop.set()
        board.join(2.0)
        os.close(master)
        os.close(slave)
    ok &= _check("saves diff all over the CLI", config.startswith("# version\n") and config.endswith("save\n"))
    ok &= _check("reads the flash over MSP despite lost replies", dump == flash, f"{len(dump or b'')} bytes")
    with tempfile.TemporaryDirectory() as tmp:
        staged = fetch_logs.stage_flash(dump or b"", Path(tmp), include_whole_flash=False)
        ok &= _check("stages one file per arming",
                     [(p.name, p.read_bytes()) for p in staged]
                     == [(f"btfl_{i:03d}.bbl", a) for i, a in enumerate(armings, start=1)])
    return ok


def test_flight_review() -> bool:
    print("flight_review: synthetic closed-loop flight")
    try:
        import numpy, scipy  # noqa: F401
    except ImportError:
        print("  [SKIP] numpy/scipy not installed")
        return True
    if not core_available():
        print("  [SKIP] betaflight_chirp_core not installed (pip install -r requirements.txt)")
        return True
    from scripts import flight_review as fr

    sc, cols, gain_10hz = _synthetic_flight()
    r = fr.review(fr.Log.from_columns(sc, cols), ["d=1.25"])
    top = next((b for b in r["by_throttle"] if b["throttle"].startswith("75")), None)
    peak = (top or {}).get("peak", {}).get("roll") or {}
    ok = _check("finds the 30 Hz shake above 75% throttle", abs(peak.get("hz", 0) - 30) <= 4, f"peak={peak}")
    ok &= _check("reports wobble growing with throttle",
                 any("grows with throttle" in text for text in r["observations"]))
    leaked = [m["t_s"] for m in r["worst_moments"] if 9.7 <= m["t_s"] <= 20.3]
    ok &= _check("stick movement kept out of the stick-still moments", not leaked, f"leaked={leaked}")
    ok &= _check("throttle-up figure withheld without throttle-ups", "ratio" not in r["throttle_ups"])
    loop = r["loop"]["roll"]
    ok &= _check("loop identified", "scenarios" in loop, str(loop.get("error", "")))
    if "scenarios" not in loop:
        return False
    at_10 = next(c for c in loop["controller"] if c["hz"] == 10)
    ok &= _check("controller gain at 10 Hz matches the simulated PID",
                 abs(at_10["gain"] / gain_10hz - 1) < 0.1, f"{at_10['gain']} vs {gain_10hz:.1f}")
    flown, more_d = (s["at"]["hover"] for s in loop["scenarios"])
    ok &= _check("crossover near the simulated 10 Hz", 7 <= (flown.get("crossover_hz") or 0) <= 14,
                 f"{flown.get('crossover_hz')} Hz")
    ok &= _check("what-if scales D noise", more_d["d_noise_vs_now"] == 1.25, str(more_d["d_noise_vs_now"]))
    ok &= _check("tune table flags the default", any(row.get("differs") is False for row in r["tune"]["rows"]))
    return ok & _landed_tail_checks(fr, sc, cols)


def _landed_tail_checks(fr, sc, cols):
    """The flight ends at 5% throttle from 52 s; add an accelerometer and land it at 56 s."""
    import numpy as np

    rng = np.random.default_rng(2)
    t = cols["time"] / 1e6
    one_g = 2048.0
    falling = np.where(cols["setpoint[3]"] / 10.0 < 12, 0.75, 1.0 + (cols["setpoint[3]"] / 10.0 - 25) / 100)
    acc_z = one_g * falling + rng.normal(0, 0.05 * one_g, len(t))

    def with_acc(z, gyro_quiet_from=None):
        out = dict(cols, **{"accSmooth[0]": np.zeros(len(t)), "accSmooth[1]": np.zeros(len(t)), "accSmooth[2]": z})
        if gyro_quiet_from is not None:
            for ax in range(3):
                g = out[f"gyroADC[{ax}]"].copy()
                g[t >= gyro_quiet_from] = rng.normal(0, 0.5, int((t >= gyro_quiet_from).sum()))
                out[f"gyroADC[{ax}]"] = g
        return out

    ok = _check("a log that ends in the air is not trimmed", fr.Log.from_columns(sc, with_acc(acc_z)).landing is None)
    ground = acc_z.copy()
    ground[t >= 56.0] = one_g + rng.normal(0, 0.005 * one_g, int((t >= 56.0).sum()))
    sat = fr.Log.from_columns(sc, with_acc(ground, 56.0)).landing or {}
    ok &= _check("sitting armed on the ground is trimmed", sat.get("reason") == "sat on the ground armed"
                 and 55.0 <= sat.get("cut_at_s", 0) <= 56.0, str(sat))
    bumped = ground.copy()
    for at in (56.0, 56.3):
        bumped[(t >= at) & (t < at + 0.02)] = 3.0 * one_g
    hit = fr.Log.from_columns(sc, with_acc(bumped, 56.0)).landing or {}
    ok &= _check("touchdown bumps are found and trimmed", hit.get("reason") == "touchdown bumps"
                 and hit.get("bumps") == 2 and 55.3 <= hit.get("cut_at_s", 0) <= 55.6, str(hit))
    kept = fr.Log.from_columns(sc, with_acc(bumped, 56.0), trim=False)
    ok &= _check("trim=False keeps the whole log", kept.landing is None and kept.t[-1] - kept.t[0] > 59)
    return ok


def main() -> int:
    results = [
        test_parse_diff(),
        test_blackbox_headers(),
        test_chirp(),
        test_analysers_smoke(),
        test_fetch_logs(),
        test_fetch_serial(),
        test_flight_review(),
    ]
    print()
    if all(results):
        print("selftest: all checks passed")
        return 0
    print("selftest: FAILURES above")
    return 1


if __name__ == "__main__":
    sys.exit(main())
