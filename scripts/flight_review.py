#!/usr/bin/env python3
"""
flight_review.py - evidence for tuning decisions from an ordinary flight log.

Works on any freestyle or cruising log (no chirp needed). It reports where the
quad wobbles, how much motor headroom and D-term noise it has, measures the
controller and the airframe response, and predicts what a candidate change
would do before anyone flies it.

Usage:
    python -m scripts.flight_review <log.bbl>
    python -m scripts.flight_review <new.bbl> --compare <old.bbl>
    python -m scripts.flight_review <log.bbl> --whatif d=1.25 --whatif tpa_rate=35
    python -m scripts.flight_review <log.bbl> --whatif p=1.2,d=1.4 --whatif dterm_lpf=150:300
    python -m scripts.flight_review <log.bbl> --json
    python -m scripts.flight_review <log.bbl> --event 99.3 --axis roll

What-if keys: p, i, d (gain multipliers), tpa_rate (percent), tpa_breakpoint
(1000-2000), dterm_lpf (extra PT1 stages, cut-offs in Hz separated by ':').
A log that runs on after touchdown is cut before the landing; --no-trim keeps it.
See references/blackbox-tuning.md for how to read the output.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _core_import import require_core  # noqa: E402
require_core()

import numpy as np  # noqa: E402
from scipy import signal as sps  # noqa: E402

from betaflight_chirp_core import decoder as bb  # noqa: E402
import blackbox_presenter as pr  # noqa: E402

AXES = ("roll", "pitch", "yaw")
THROTTLE_BANDS = ((0, 15), (15, 35), (35, 55), (55, 75), (75, 101))
LOOP_FREQS = (6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 34, 38)
WOBBLE_BAND_HZ = (10.0, 100.0)
STILL_DPS = 100.0
SETTLE_S = 0.3
PUNCH_FROM_PCT = 15.0
MIN_PUNCHES = 3
RELIABLE_COHERENCE = 0.3
WINDOW_S = 0.5
MIN_WINDOWS = 8
TRUST_STILL_WINDOWS = 40
EVENT_STEP_MS = 10
GROUND_THROTTLE_PCT = 12.0
GROUND_GYRO_DPS = 20.0
GROUND_ACC_BAND = 0.15
IMPACT_SEARCH_S = 4.0
IMPACT_CHAIN_S = 1.0
TRIM_MARGIN_S = 0.5
# (blackbox header key, CLI name, default on Betaflight 2025.12 and later)
TUNE_KEYS = (
    ("rollPID", "p_roll, i_roll, d_roll", [45, 80, 30]),
    ("pitchPID", "p_pitch, i_pitch, d_pitch", [47, 84, 34]),
    ("yawPID", "p_yaw, i_yaw, d_yaw", [45, 80, 0]),
    ("d_max", "d_max_roll, d_max_pitch, d_max_yaw", [40, 46, 0]),
    ("ff_weight", "f_roll, f_pitch, f_yaw", [120, 125, 120]),
    ("tpa_rate", "tpa_rate", 65),
    ("tpa_breakpoint", "tpa_breakpoint", 1350),
    ("dterm_lpf_dyn_hz", "dterm_lpf1_dyn_min_hz, dterm_lpf1_dyn_max_hz", [75, 150]),
    ("dterm_lpf_hz", "dterm_lpf1_static_hz", 75),
    ("dterm_lpf2_hz", "dterm_lpf2_static_hz", 150),
    ("gyro_lowpass_dyn_hz", "gyro_lpf1_dyn_min_hz, gyro_lpf1_dyn_max_hz", [250, 500]),
    ("gyro_lowpass_hz", "gyro_lpf1_static_hz", 250),
    ("gyro_lowpass2_hz", "gyro_lpf2_static_hz", 500),
    ("dyn_notch_count", "dyn_notch_count", 3),
    ("dynamic_idle_min_rpm", "dyn_idle_min_rpm", 0),
    ("motor_idle", "motor_idle", 550),
    ("anti_gravity_gain", "anti_gravity_gain", 80),
    ("iterm_relax_cutoff", "iterm_relax_cutoff", 15),
    ("ff_jitter_factor", "feedforward_jitter_factor", 7),
    ("ff_smooth_factor", "feedforward_smooth_factor", 65),
    ("rc_smoothing_auto_factor", "rc_smoothing_auto_factor", 30),
    ("vbat_sag_compensation", "vbat_sag_compensation", 0),
    ("thrust_linear", "thrust_linear", 0),
    ("motor_output_limit", "motor_output_limit", 100),
    ("motor_poles", "motor_poles", 14),
)
IGNORED_SETTING_KEYS = {
    "Log start datetime", "vbatref", "acc_1G", "gyroScale", "Firmware date",
    "Craft name", "currentSensor", "vbatcellvoltage", "fields_disabled_mask",
}


class Log:
    """Decoded main frames in physical units plus the header settings."""

    def __init__(self, path, session=None, trim=True):
        if not Path(path).is_file():
            sys.exit(f"error: no such log file: {path}")
        raw = Path(path).read_bytes()
        ranges = bb.split_sessions(raw)
        if not ranges:
            sys.exit(f"error: no blackbox session found in {path}")
        idx = (session or 1) - 1
        if idx >= len(ranges):
            sys.exit(f"error: {path} has {len(ranges)} session(s)")
        parser = bb.FlightLogParser(raw, *ranges[idx])
        parser.parse_header()
        parser.parse_data()
        if len(parser.main_frames) < 2000:
            sys.exit(f"error: {path} holds too little flight data to review")
        arr = np.asarray(parser.main_frames, dtype=np.float64)
        self._load(str(path), parser.sys_config,
                   {n: arr[:, i] for i, n in enumerate(parser.main_field_names)}, trim)

    @classmethod
    def from_columns(cls, sys_config, cols, path="synthetic", trim=True):
        """Build a log from raw column arrays (used by the self-test)."""
        log = cls.__new__(cls)
        log._load(path, sys_config, {k: np.asarray(v, dtype=np.float64) for k, v in cols.items()}, trim)
        return log

    def _load(self, path, sys_config, cols, trim=True):
        self._load_columns(path, sys_config, cols)
        self.landing = landed_tail(self) if trim else None
        if self.landing:
            cut = self.landing["index"]
            self._load_columns(path, sys_config, {k: v[:cut] for k, v in cols.items()})

    def _load_columns(self, path, sys_config, cols):
        self.path = path
        self.sc = sys_config
        self.cols = cols
        names = list(cols)
        needed = ["time", "motor[0]"] + [f"{p}[{i}]" for p in ("gyroADC", "setpoint") for i in range(3)]
        missing = [c for c in needed + ["setpoint[3]"] if c not in cols]
        if missing:
            sys.exit(f"error: {path} does not log {', '.join(missing)}; enable gyro, setpoint and "
                     "motor logging (blackbox_disable_* = OFF) and record again")
        hr = 10.0 if self.sc.get("blackbox_high_resolution") else 1.0
        self.t = self.cols["time"] * 1e-6
        self.fs = 1.0 / float(np.median(np.diff(self.t)))
        self.n = len(self.t)
        self.gyro = np.column_stack(
            [pr.gyro_raw_to_dps(self.sc, self.cols[f"gyroADC[{i}]"] / hr) for i in range(3)])
        self.setpoint = np.column_stack([self.cols[f"setpoint[{i}]"] / hr for i in range(3)])
        self.throttle = self.cols["setpoint[3]"] / 10.0
        self.n_motors = pr.num_motors(names)
        self.motors = np.column_stack([self.cols[f"motor[{i}]"] for i in range(self.n_motors)])
        self.slowest_rpm = None
        if all(f"eRPM[{i}]" in cols for i in range(self.n_motors)):
            poles = self.sc.get("motor_poles") or 14
            self.slowest_rpm = np.column_stack(
                [cols[f"eRPM[{i}]"] for i in range(self.n_motors)]).min(axis=1) * 200.0 / poles
        out = self.sc.get("motorOutput")
        if isinstance(out, (list, tuple)) and len(out) == 2:
            self.motor_floor, self.motor_cap = float(out[0]), float(out[1])
        else:
            self.motor_floor, self.motor_cap = float(self.motors.min()), float(self.motors.max())
        self.motor_span = max(2047.0 - self.motor_floor, 1.0)
        self.vbat = None
        if "vbatLatest" in self.cols:
            self.vbat = self.cols["vbatLatest"] * pr.vbat_to_volts(self.sc, 1.0)

    def term(self, name, axis):
        col = self.cols.get(f"axis{name}[{axis}]")
        return col if col is not None else np.zeros(self.n)

    def pid_sum(self, axis, terms="PIDF"):
        return sum(self.term(k, axis) for k in terms)

    def stick_still(self, limit=150.0):
        return np.abs(self.setpoint).max(axis=1) < limit

    def settled(self, limit=STILL_DPS, margin_s=SETTLE_S):
        """Sticks still now and for margin_s either side, so stick moves cannot leak in."""
        moving = (~self.stick_still(limit)).astype(float)
        k = int(margin_s * self.fs)
        return np.convolve(moving, np.ones(2 * k + 1), mode="same") < 0.5

    def tpa(self):
        return {
            "rate": float(self.sc.get("tpa_rate", 0) or 0),
            "breakpoint": float(self.sc.get("tpa_breakpoint", 2000) or 2000),
            "mode": "D" if self.sc.get("tpa_mode", 1) in (1, "D") else "PD",
        }


def _smooth(x, k):
    """Moving average over k samples, without sagging at the ends of the log."""
    w = np.ones(k)
    return np.convolve(x, w, mode="same") / np.convolve(np.ones(len(x)), w, mode="same")


def landed_tail(log):
    """Where the flight ends if the log ran on after touchdown, or None. See blackbox-tuning.md."""
    if not all(f"accSmooth[{i}]" in log.cols for i in range(3)):
        return None
    amag = np.linalg.norm(np.column_stack([log.cols[f"accSmooth[{i}]"] for i in range(3)]), axis=1)
    hover = (log.throttle >= 15) & (log.throttle <= 35)
    if hover.sum() < log.fs:
        return None
    one_g = float(np.median(amag[hover]))
    k = max(int(0.2 * log.fs), 1)
    level = _smooth(amag, k)
    spread = np.sqrt(np.maximum(_smooth(amag ** 2, k) - level ** 2, 0.0))
    quiet = _smooth(np.abs(log.gyro).max(axis=1), k)
    ground = ((log.throttle < GROUND_THROTTLE_PCT) & (np.abs(level / one_g - 1) < GROUND_ACC_BAND)
              & (spread < 0.05 * one_g) & (quiet < GROUND_GYRO_DPS))
    settled = _smooth(ground.astype(float), max(int(0.5 * log.fs), 1)) > 0.8
    moving = np.flatnonzero(~settled)
    rest_start = int(moving[-1]) + 1 if len(moving) else 0
    rest_s = (log.n - rest_start) / log.fs
    jolt = amag - _smooth(amag, max(int(0.1 * log.fs), 1))
    limit = max(6.0 * float(jolt[log.throttle >= 15].std()), 0.5 * one_g)
    lo = max(0, rest_start - int(IMPACT_SEARCH_S * log.fs))
    hits = [int(i) for i in np.flatnonzero(np.abs(jolt[lo:rest_start]) > limit) + lo if log.throttle[i] < 25]
    first = None
    if hits and (rest_start - hits[-1]) / log.fs <= 2.0:
        first = hits[-1]
        for i in reversed(hits):
            if (first - i) / log.fs > IMPACT_CHAIN_S:
                break
            first = i
        if np.mean(log.throttle[first:] < 25) < 0.9:
            first = None
    bumps = 0
    if first is not None:
        chain = [i for i in hits if i >= first]
        bumps = 1 + sum(1 for a, b in zip(chain, chain[1:]) if (b - a) / log.fs > 0.1)
    if first is not None and (rest_s >= 0.5 or rest_start == log.n):
        reason, start = "touchdown bumps", first
    elif rest_s >= 1.0:
        reason, start = "sat on the ground armed", rest_start
    else:
        return None
    cut = max(int(start - TRIM_MARGIN_S * log.fs), 0)
    if cut < 2000:
        return None
    t0 = log.t[0]
    return {"index": cut, "reason": reason, "cut_at_s": round(float(log.t[cut] - t0), 1),
            "removed_s": round(float(log.t[-1] - log.t[cut]), 1),
            "on_ground_s": round(rest_s, 1), "bumps": bumps}


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else float("nan")


def _sos(kind, cut, fs):
    nyq = fs / 2.0
    if kind == "band":
        cut = (cut[0], min(cut[1], nyq * 0.9))
    elif cut >= nyq * 0.9:
        return None
    return sps.butter(4, cut, btype=kind, fs=fs, output="sos")


def _window_starts(mask, n, need=1.0):
    step = max(n // 4, 1)
    return [s for s in range(0, len(mask) - n, step) if mask[s:s + n].mean() >= need]


def _cross(x, y, starts, n, fs):
    w = np.hanning(n)
    sxy = sxx = syy = 0.0
    for s in starts:
        fx = np.fft.rfft(sps.detrend(x[s:s + n]) * w)
        fy = np.fft.rfft(sps.detrend(y[s:s + n]) * w)
        sxy = sxy + np.conj(fx) * fy
        sxx = sxx + np.abs(fx) ** 2
        syy = syy + np.abs(fy) ** 2
    return np.fft.rfftfreq(n, 1.0 / fs), sxy, sxx, syy


def _pick(f, v, fq, width=0.15):
    m = (f >= fq * (1 - width)) & (f <= fq * (1 + width))
    return v[m].mean() if m.any() else np.nan


def envelope(log):
    hi = (log.motors >= log.motor_cap - 2).any(axis=1)
    lo = (log.motors <= log.motor_floor + 2).any(axis=1)
    clipped = (log.motors.max(axis=1) >= log.motor_cap - 2) & (log.motors.min(axis=1) <= log.motor_floor + 2)
    bands = []
    for a, b in THROTTLE_BANDS:
        m = (log.throttle >= a) & (log.throttle < b)
        if m.mean() < 0.005:
            continue
        bands.append({
            "throttle": f"{a}-{min(b, 100)}%",
            "time_pct": round(float(m.mean()) * 100, 1),
            "motor_at_cap_pct": round(float(hi[m].mean()) * 100, 1),
            "motor_at_floor_pct": round(float(lo[m].mean()) * 100, 1),
            "correction_clipped_pct": round(float(clipped[m].mean()) * 100, 1),
        })
    out = {
        "duration_s": round(float(log.t[-1] - log.t[0]), 1),
        "sample_rate_hz": round(log.fs),
        "motor_cap_pct": round((log.motor_cap - 48) / (2047 - 48) * 100),
        "bands": bands,
    }
    if log.vbat is not None:
        out["vbat"] = {
            "start": round(float(log.vbat[:int(log.fs)].mean()), 2),
            "end": round(float(log.vbat[-int(log.fs):].mean()), 2),
            "p1": round(float(np.percentile(log.vbat, 1)), 2),
            "min": round(float(log.vbat.min()), 2),
            "cells": pr.num_cells_estimate(log.sc, list(log.cols)),
        }
    low = log.throttle < 15
    if log.slowest_rpm is not None and low.sum() > log.fs:
        out["slowest_motor_rpm_below_15pct"] = {
            "median": round(float(np.median(log.slowest_rpm[low])), -1),
            "lowest_5pct": round(float(np.percentile(log.slowest_rpm[low], 5)), -1),
        }
    return out


def _band_error(log):
    if getattr(log, "_band_err", None) is None:
        bp = _sos("band", WOBBLE_BAND_HZ, log.fs)
        log._band_err = np.column_stack(
            [sps.sosfiltfilt(bp, log.gyro[:, i] - log.setpoint[:, i]) for i in range(3)])
    return log._band_err


def _peak_over_trend(x, starts, n, fs):
    """Frequency standing furthest above the falling trend of the spectrum, in dB."""
    f, _, sxx, _ = _cross(x, x, starts, n, fs)
    m = (f >= WOBBLE_BAND_HZ[0]) & (f <= min(WOBBLE_BAND_HZ[1], fs / 2.2)) & (sxx > 0)
    if m.sum() < 8:
        return None
    lf, lp = np.log(f[m]), np.log(sxx[m])
    resid = lp - np.polyval(np.polyfit(lf, lp, 1), lf)
    j = int(np.argmax(resid))
    db = float(resid[j] * 10.0 / np.log(10.0))
    return {"hz": round(float(f[m][j])), "db_over_trend": round(db, 1)} if db >= 4.0 else None


def wobble_and_noise(log):
    """Stick-still wobble, D-term level and motor dither per throttle band."""
    still = log.settled()
    hp = _sos("high", 150.0, log.fs)
    err = _band_error(log)
    raw_err = log.gyro - log.setpoint
    dither = sps.sosfiltfilt(hp, log.motors, axis=0) if hp is not None else None
    n = int(WINDOW_S * log.fs)
    rows = []
    for a, b in THROTTLE_BANDS:
        band = (log.throttle >= a) & (log.throttle < b)
        quiet = band & still
        if quiet.sum() < log.fs * 2:
            continue
        starts = _window_starts(quiet, n)
        row = {
            "throttle": f"{a}-{min(b, 100)}%",
            "still_seconds": round(float(quiet.sum() / log.fs), 1),
            "wobble_dps": {AXES[i]: round(_rms(err[quiet, i]), 1) for i in range(3)},
            "peak": {AXES[i]: (_peak_over_trend(raw_err[:, i], starts, n, log.fs)
                               if len(starts) >= MIN_WINDOWS else None) for i in range(2)},
            "d_rms": {AXES[i]: round(_rms(log.term("D", i)[band]) / 10.0, 1) for i in range(2)},
        }
        if dither is not None:
            row["motor_dither_pct"] = round(_rms(dither[band]) / log.motor_span * 100, 1)
        rows.append(row)
    return rows


def worst_moments(log, count=6):
    """The largest stick-still wobble bursts, with what the throttle was doing."""
    err = _band_error(log)[:, :2]
    k = max(int(0.05 * log.fs), 1)
    env = np.convolve(np.abs(err).max(axis=1), np.ones(k) / k, mode="same")
    env[~log.settled()] = 0.0
    half = back = int(SETTLE_S * log.fs)
    picked = []
    for i in np.argsort(env)[::-1]:
        if env[i] <= 0 or len(picked) == count:
            break
        if i < half or i > log.n - half:
            continue
        if all(abs(log.t[i] - log.t[j]) > 1.0 for j in picked):
            picked.append(int(i))
    out = []
    for i in sorted(picked):
        seg = slice(i - half, i + half)
        raw = (log.gyro[seg, :2] - log.setpoint[seg, :2])
        ax = int(np.argmax(np.ptp(err[seg], axis=0)))
        f, p = sps.periodogram(sps.detrend(raw[:, ax]) * np.hanning(len(raw)), fs=log.fs)
        m = (f >= 4.0) & (f <= WOBBLE_BAND_HZ[1])
        out.append({
            "t_s": round(float(log.t[i] - log.t[0]), 1),
            "axis": AXES[ax],
            "swing_dps": round(float(np.ptp(err[seg, ax]))),
            "hz": round(float(f[m][int(np.argmax(p[m]))])),
            "throttle_pct": round(float(log.throttle[i])),
            "throttle_before_pct": round(float(log.throttle[i - back])),
            "motor_at_cap_pct": round(float((log.motors[seg] >= log.motor_cap - 2).any(axis=1).mean()) * 100),
            "vbat_min": round(float(log.vbat[seg].min()), 2) if log.vbat is not None else None,
            "slowest_rpm_before": (round(float(log.slowest_rpm[i - back:i + 1].min()), -1)
                                   if log.slowest_rpm is not None else None),
        })
    return out


def throttle_ups(log):
    """Wobble in the half second after throttle rises from under 15%, against ordinary flight."""
    err = _band_error(log)[:, :2]
    settled = log.settled()
    n, hold = int(WINDOW_S * log.fs), int(0.15 * log.fs)
    low = log.throttle < PUNCH_FROM_PCT
    after = np.zeros(log.n, dtype=bool)
    events, wobble, rpm = 0, [], []
    for i in np.flatnonzero(low[:-1] & ~low[1:]) + 1:
        if i < hold or i + n > log.n or not low[i - hold:i].all():
            continue
        events += 1
        after[i:i + 2 * n] = True
        keep = settled[i:i + n]
        if keep.sum() < n // 2:
            continue
        wobble.append(max(_rms(err[i:i + n][keep, a]) for a in range(2)))
        if log.slowest_rpm is not None:
            rpm.append(float(log.slowest_rpm[i - hold:i + 1].min()))
    ordinary = [max(_rms(err[s:s + n, a]) for a in range(2))
                for s in _window_starts(settled & ~after & ~low, n)]
    out = {"events": events, "usable": len(wobble), "ordinary_windows": len(ordinary)}
    if len(wobble) >= MIN_PUNCHES and len(ordinary) >= MIN_WINDOWS:
        out["wobble_dps"] = round(float(np.median(wobble)), 1)
        out["ordinary_dps"] = round(float(np.median(ordinary)), 1)
        out["ratio"] = round(out["wobble_dps"] / max(out["ordinary_dps"], 1e-9), 1)
        if rpm:
            out["slowest_rpm_before"] = round(float(np.median(rpm)), -1)
    return out


def tracking(log):
    out = {}
    n = int(WINDOW_S * log.fs)
    for i, ax in enumerate(AXES):
        r, y = log.setpoint[:, i], log.gyro[:, i]
        act = np.convolve((np.abs(r) > 150).astype(float), np.ones(n) / n, mode="same") > 0.1
        if act.sum() < log.fs * 1.5:
            out[ax] = None
            continue
        a, b = r[act] - r[act].mean(), y[act] - y[act].mean()
        max_lag = int(0.05 * log.fs)
        lags = np.arange(0, max_lag + 1)
        cc = [np.dot(a[:len(a) - k], b[k:]) for k in lags]
        e = y[act] - r[act]
        out[ax] = {
            "active_pct": round(float(act.mean()) * 100, 1),
            "lag_ms": round(float(lags[int(np.argmax(cc))]) / log.fs * 1000, 1),
            "error_pct_of_setpoint": round(_rms(e) / max(_rms(r[act]), 1e-9) * 100, 1),
        }
    return out


def _tpa_factor(tpa, throttle_pct):
    thr = 1000.0 + 10.0 * throttle_pct
    if thr <= tpa["breakpoint"] or tpa["breakpoint"] >= 2000:
        return 1.0
    return 1.0 - tpa["rate"] / 100.0 * (thr - tpa["breakpoint"]) / (2000.0 - tpa["breakpoint"])


def identify(log, axis):
    """Controller terms (stick-still, below the TPA breakpoint) and plant (setpoint as instrument)."""
    n = int(WINDOW_S * log.fs)
    tpa = log.tpa()
    bp_pct = (tpa["breakpoint"] - 1000.0) / 10.0
    y, r = log.gyro[:, axis], log.setpoint[:, axis]
    fac = np.array([_tpa_factor(tpa, v) for v in np.arange(0.0, 100.5, 0.5)])[
        np.clip(np.round(log.throttle * 2).astype(int), 0, 200)]
    below = log.throttle < bp_pct if bp_pct > 20 else fac >= 0.3
    quiet = log.stick_still(100.0) & (log.throttle >= 15) & below
    scale = {"P": fac if tpa["mode"] == "PD" else 1.0, "I": 1.0, "D": fac}
    q_starts = _window_starts(quiet, n)
    drive = np.abs(np.gradient(r)) * log.fs > 300
    a_starts = _window_starts(drive, n, need=0.3)
    if len(q_starts) < MIN_WINDOWS or len(a_starts) < MIN_WINDOWS:
        return {"error": f"too little data: {len(q_starts)} stick-still and {len(a_starts)} "
                         f"stick-active half-second windows (need {MIN_WINDOWS} of each)"}
    terms = {}
    for k in "PID":
        f, syk, syy, _ = _cross(y, log.term(k, axis) / np.maximum(scale[k], 0.3), q_starts, n, log.fs)
        terms[k] = np.array([-_pick(f, syk, fq) / _pick(f, syy, fq) for fq in LOOP_FREQS])
    f, sry, srr, syy = _cross(r, y, a_starts, n, log.fs)
    _, sru, _, suu = _cross(r, log.pid_sum(axis), a_starts, n, log.fs)
    plant = np.array([_pick(f, sry, fq) / _pick(f, sru, fq) for fq in LOOP_FREQS])
    coh = np.array([min(abs(_pick(f, sry, fq)) ** 2 / (_pick(f, srr, fq) * _pick(f, syy, fq)),
                        abs(_pick(f, sru, fq)) ** 2 / (_pick(f, srr, fq) * _pick(f, suu, fq)))
                    for fq in LOOP_FREQS])
    fd, pd_ = sps.welch(log.term("D", axis), fs=log.fs, nperseg=min(1024, log.n // 8))
    return {"terms": terms, "plant": plant, "coherence": coh,
            "windows": {"still": len(q_starts), "active": len(a_starts)},
            "d_psd": (fd, pd_), "tpa": tpa}


def _loop_metrics(loop, coh):
    freqs = np.array(LOOP_FREQS, dtype=float)
    ok = coh >= RELIABLE_COHERENCE
    top = float(freqs[ok].max()) if ok.any() else float(freqs[0])
    use = freqs <= max(top, 14.0)
    mag = np.abs(loop)
    sens = np.abs(1.0 / (1.0 + loop))
    out = {"reliable_to_hz": top,
           "sensitivity_peak": round(float(sens[use].max()), 2),
           "sensitivity_peak_hz": float(freqs[use][int(np.argmax(sens[use]))])}
    phase = np.degrees(np.unwrap(np.angle(loop)))
    cross = None
    for k in range(len(freqs) - 1):
        if mag[k] >= 1.0 > mag[k + 1]:
            w = (np.log(mag[k]) - 0.0) / (np.log(mag[k]) - np.log(mag[k + 1]))
            cross = (freqs[k] + w * (freqs[k + 1] - freqs[k]), phase[k] + w * (phase[k + 1] - phase[k]))
            break
    if cross is None:
        out["crossover_hz"] = None
        out["note"] = ("loop gain is below 1 across the measured band" if mag[0] < 1.0
                       else "loop gain stays above 1 across the measured band")
        return out
    out["crossover_hz"] = round(float(cross[0]), 1)
    out["phase_margin_deg"] = round(float(((cross[1] + 180.0) + 180.0) % 360.0 - 180.0))
    near = int(np.argmin(np.abs(freqs - cross[0])))
    out["confidence"] = "ok" if coh[near] >= 0.5 else "low"
    return out


def predict(ident, scenario, throttle_pct):
    """Loop metrics and relative D noise for a scenario at one throttle."""
    tpa = dict(ident["tpa"])
    base_tpa = _tpa_factor(tpa, throttle_pct)
    tpa["rate"] = scenario.get("tpa_rate", tpa["rate"])
    tpa["breakpoint"] = scenario.get("tpa_breakpoint", tpa["breakpoint"])
    fac = _tpa_factor(tpa, throttle_pct)
    freqs = np.array(LOOP_FREQS, dtype=float)
    lpf = np.ones(len(freqs), dtype=complex)
    fd, pd_ = ident["d_psd"]
    lpf_noise = np.ones(len(fd))
    for fc in scenario.get("dterm_lpf", ()):
        lpf = lpf / (1.0 + 1j * freqs / fc)
        lpf_noise = lpf_noise / (1.0 + (fd / fc) ** 2)
    t = ident["terms"]
    p_fac = fac if tpa["mode"] == "PD" else 1.0
    ctrl = (scenario.get("p", 1.0) * p_fac * t["P"]
            + scenario.get("d", 1.0) * fac * lpf * t["D"]
            + scenario.get("i", 1.0) * t["I"])
    out = _loop_metrics(ctrl * ident["plant"], ident["coherence"])
    kept = float(np.sqrt((pd_ * lpf_noise).sum() / pd_.sum())) if pd_.sum() > 0 else 1.0
    noise = scenario.get("d", 1.0) * fac / max(base_tpa, 1e-6) * kept
    out["d_noise_vs_now"] = round(noise, 2)
    out["d_kept_pct"] = round(fac * 100)
    return out


def parse_whatif(text):
    scenario = {}
    for part in text.split(","):
        if "=" not in part:
            sys.exit(f"error: --whatif expects key=value, got '{part}'")
        key, val = (s.strip() for s in part.split("=", 1))
        if key in ("p", "i", "d", "tpa_rate", "tpa_breakpoint"):
            scenario[key] = float(val)
        elif key == "dterm_lpf":
            scenario[key] = tuple(float(v) for v in val.split(":") if v)
        else:
            sys.exit(f"error: unknown --whatif key '{key}' (p, i, d, tpa_rate, tpa_breakpoint, dterm_lpf)")
    return scenario


def tune_as_logged(log):
    """Header tune values beside the 2025.12+ firmware default, in CLI names."""
    known = _firmware_year(log.sc) >= 2025
    rows = []
    for key, name, default in TUNE_KEYS:
        if key not in log.sc:
            continue
        value = log.sc[key]
        row = {"setting": name, "value": value}
        if known:
            row["default"] = default
            row["differs"] = list(value) != list(default) if isinstance(value, (list, tuple)) else value != default
        rows.append(row)
    return {"defaults_known": known, "rows": rows}


def _firmware_year(sc):
    try:
        return int(str(sc.get("firmwareVersion", "0")).split(".")[0])
    except ValueError:
        return 0


def observations(log, r):
    """Plain statements of what the log shows, each with its numbers. Evidence, not advice."""
    out = []
    env, bands = r["envelope"], r["by_throttle"]
    top = env["bands"][-1] if env["bands"] else None
    if top and top["throttle"].startswith("75") and top["motor_at_cap_pct"] >= 10:
        out.append(f"A motor sits at its cap {top['motor_at_cap_pct']}% of the time above 75% throttle "
                   f"(cap {env['motor_cap_pct']}%). The mixer keeps the correction by slowing the other "
                   "motors, so this costs thrust, not control: expected when flying near full throttle.")
    worst_clip = max((b["correction_clipped_pct"] for b in env["bands"]), default=0)
    if worst_clip >= 1:
        out.append(f"Motor commands filled the whole range up to {worst_clip}% of the time in one throttle "
                   "band (one motor at the cap while another is at the floor). That is either a correction "
                   "too large to deliver or noise in the motor commands: read it beside the motor dither "
                   "and D-term columns for the same band before calling it lost control.")
    if log.sc.get("vbat_sag_compensation") or log.sc.get("dynamic_idle_min_rpm"):
        out.append("Sag compensation or dynamic idle was on, and both move the motor limits during the "
                   "flight, so the cap and floor columns under-count in this log.")
    low = env["bands"][0] if env["bands"] else None
    if low and low["throttle"].startswith("0") and low["motor_at_floor_pct"] >= 10:
        rpm = env.get("slowest_motor_rpm_below_15pct")
        turns = (f" The slowest motor turns at {rpm['median']:.0f} rpm on average there and under "
                 f"{rpm['lowest_5pct']:.0f} rpm for 5% of that time.") if rpm else ""
        out.append(f"Below 15% throttle the slowest motor sits at its idle floor {low['motor_at_floor_pct']}% "
                   "of the time. Airmode lifts the other motors to keep the correction, so control is kept; "
                   f"dynamic idle is the setting that governs how slowly that motor may turn.{turns}")
    ups = r["throttle_ups"]
    if "ratio" in ups:
        verdict = ("That is the usual propwash pattern." if ups["ratio"] >= 1.5 else
                   "Throttle-up is not where this quad wobbles most." if ups["ratio"] < 1.2 else
                   "A small difference: do not build on it alone.")
        out.append(f"After throttle rose from under {PUNCH_FROM_PCT:.0f}% with sticks still ({ups['usable']} "
                   f"times) the wobble was {ups['wobble_dps']} deg/s against {ups['ordinary_dps']} deg/s in "
                   f"ordinary stick-still flight (x{ups['ratio']}). {verdict}")
    else:
        out.append(f"Only {ups['usable']} throttle-ups from under {PUNCH_FROM_PCT:.0f}% had the sticks still "
                   f"(of {ups['events']} in the flight): too few to measure propwash. Ask for a flight with "
                   "straight descents followed by a firm throttle-up, hands off roll and pitch.")
    moments = r["worst_moments"]
    if moments:
        pinned = [m for m in moments if m["motor_at_cap_pct"] >= 30]
        if pinned:
            out.append(f"{len(pinned)} of the {len(moments)} worst stick-still wobbles happened with a motor "
                       "at its cap (high throttle).")
    else:
        out.append("The sticks were hardly ever still for 0.6 s, so the stick-still figures rest on thin data.")
    if len(bands) >= 2:
        for ax in AXES[:2]:
            calm = min(b["wobble_dps"][ax] for b in bands[:-1])
            last = bands[-1]["wobble_dps"][ax]
            if calm > 0 and last / calm >= 1.5 and bands[-1]["throttle"].startswith("75"):
                out.append(f"Stick-still wobble on {ax} grows with throttle: {calm} deg/s at its calmest, "
                           f"{last} deg/s above 75% (x{last / calm:.1f}), the latter from "
                           f"{bands[-1]['still_seconds']} s of stick-still flight.")
    dither = [b["motor_dither_pct"] for b in bands if "motor_dither_pct" in b]
    if dither and max(dither) >= 4:
        out.append(f"Motor commands carry up to {max(dither)}% of their range as dither above 150 Hz. "
                   "That is D-term and gyro noise reaching the motors: heat and wasted current, and no "
                   "room to raise D without more filtering.")
    elif dither and max(dither) <= 1.5:
        out.append(f"Motor dither above 150 Hz is low (at most {max(dither)}% of range): there is noise "
                   "headroom for more D or lighter D-term filtering.")
    sc = log.sc
    dyn = sc.get("dterm_lpf_dyn_hz") or [0, 0]
    if not sc.get("dterm_lpf_hz") and not any(dyn) and not sc.get("dterm_lpf2_hz") and "dterm_lpf2_hz" in sc:
        out.append("The D-term has no lowpass filter at all (firmware default is 75 to 150 Hz dynamic "
                   "plus 150 Hz). Check with the pilot whether that is deliberate before building on it.")
    v = env.get("vbat")
    if v and v.get("cells") and v["p1"] / v["cells"] < 3.2:
        out.append(f"Battery sagged below {v['p1']} V ({v['p1'] / v['cells']:.2f} V per cell) for 1% of the "
                   "flight. Low voltage alone caps the motors and makes the end of a pack feel loose.")
    for ax, tr in r["tracking"].items():
        if ax != "yaw" and (tr is None or tr["active_pct"] < 5):
            share = f"{tr['active_pct']}% of the flight" if tr else "under 1.5 s in total"
            out.append(f"Little stick activity on {ax} ({share}): its loop estimate and tracking figures "
                       "rest on thin data.")
    for ax, loop in r["loop"].items():
        if loop.get("distrust"):
            out.append(f"The {ax} loop estimate is not trustworthy in this log ({'; '.join(loop['distrust'])}): "
                       "leave it and its what-if rows out of the case for any change.")
    return out


def _loop_distrust(entry):
    """Reasons the as-flown loop estimate cannot be used to rank changes; empty if none."""
    reasons = []
    still = entry["windows"]["still"]
    if still < TRUST_STILL_WINDOWS:
        reasons.append(f"only {still} stick-still windows (want {TRUST_STILL_WINDOWS})")
    flown = entry["scenarios"][0]["at"].values()
    if not any(m.get("crossover_hz") for m in flown):
        reasons.append("no crossover found at any throttle")
    return reasons


def event_window(log, t_s, axis, span_s=0.4):
    """Raw traces around one moment, one row per EVENT_STEP_MS, time as in worst_moments."""
    rel = log.t - log.t[0]
    if not 0 <= t_s <= rel[-1]:
        sys.exit(f"error: --event {t_s} is outside the log (0 to {rel[-1]:.1f} s)")
    step = max(1, int(round(EVENT_STEP_MS * log.fs / 1000.0)))
    sel = np.flatnonzero(np.abs(rel - t_s) <= span_s)[::step]
    rows = []
    for i in sel:
        row = {"t_s": round(float(rel[i]), 3),
               "throttle_pct": round(float(log.throttle[i]), 1),
               "setpoint_dps": round(float(log.setpoint[i, axis])),
               "gyro_dps": round(float(log.gyro[i, axis])),
               **{k: round(float(log.term(k, axis)[i])) for k in "PIDF"},
               "motors_pct": [round(float((m - log.motor_floor) / log.motor_span * 100))
                              for m in log.motors[i]]}
        row["error_dps"] = row["gyro_dps"] - row["setpoint_dps"]
        if log.slowest_rpm is not None:
            row["slowest_rpm"] = round(float(log.slowest_rpm[i]), -1)
        if log.vbat is not None:
            row["vbat"] = round(float(log.vbat[i]), 2)
        rows.append(row)
    return {"file": log.path, "t_s": t_s, "axis": AXES[axis], "span_s": span_s, "rows": rows}


def _print_event(ev):
    print(f"== {Path(ev['file']).name}: {ev['axis']} around {ev['t_s']} s"
          f" (+/- {ev['span_s']} s, one row per {EVENT_STEP_MS} ms)")
    print("   time    thr%  setpt   gyro  error     P     I     D     F   motors % of range   slowest rpm  volts")
    for r in ev["rows"]:
        motors = " ".join(f"{m:3d}" for m in r["motors_pct"])
        rpm = f"{r['slowest_rpm']:8.0f}" if "slowest_rpm" in r else "     n/a"
        volts = f"{r['vbat']:5.2f}" if "vbat" in r else "  n/a"
        print(f"   {r['t_s']:7.3f} {r['throttle_pct']:5.1f}  {r['setpoint_dps']:5d}  {r['gyro_dps']:5d}  {r['error_dps']:5d}"
              f" {r['P']:5d} {r['I']:5d} {r['D']:5d} {r['F']:5d}   {motors:17s}   {rpm}     {volts}")


def review(log, whatifs):
    out = {"file": log.path,
           "firmware": log.sc.get("Firmware revision"),
           "landing": {k: v for k, v in log.landing.items() if k != "index"} if log.landing else None,
           "tune": tune_as_logged(log),
           "envelope": envelope(log),
           "by_throttle": wobble_and_noise(log),
           "worst_moments": worst_moments(log),
           "throttle_ups": throttle_ups(log),
           "tracking": tracking(log),
           "loop": {}}
    for i, ax in enumerate(AXES[:2]):
        ident = identify(log, i)
        if "error" in ident:
            out["loop"][ax] = ident
            continue
        freqs = LOOP_FREQS
        t = ident["terms"]
        ctrl = t["P"] + t["I"] + t["D"]
        entry = {
            "windows": ident["windows"],
            "controller": [{"hz": fq,
                            "gain": round(float(abs(ctrl[k])), 2),
                            "phase_lead_deg": round(float(np.degrees(np.angle(ctrl[k])))),
                            "d_phase_deg": round(float(np.degrees(np.angle(t["D"][k])))),
                            "plant_gain": round(float(abs(ident["plant"][k])), 3),
                            "plant_phase_deg": round(float(np.degrees(np.angle(ident["plant"][k])))),
                            "coherence": round(float(ident["coherence"][k]), 2)}
                           for k, fq in enumerate(freqs)],
            "scenarios": [],
        }
        scenarios = [("as flown", {})] + [(w, parse_whatif(w)) for w in whatifs]
        for label, sc in scenarios:
            entry["scenarios"].append({
                "label": label,
                "at": {name: predict(ident, sc, thr)
                       for name, thr in (("hover", 25), ("75% throttle", 75), ("full throttle", 100))}})
        entry["distrust"] = _loop_distrust(entry)
        entry["trusted"] = not entry["distrust"]
        out["loop"][ax] = entry
    out["observations"] = observations(log, out)
    return out


def _settings_diff(old, new):
    rows = []
    for key in sorted(set(old) | set(new)):
        if key in IGNORED_SETTING_KEYS:
            continue
        a, b = old.get(key), new.get(key)
        if a != b:
            rows.append((key, a, b))
    return rows


def _print_review(r):
    env = r["envelope"]
    print(f"== {Path(r['file']).name}: {env['duration_s']} s at {env['sample_rate_hz']} Hz, {r['firmware']}")
    if "vbat" in env:
        v = env["vbat"]
        print(f"   battery: {v['start']} V at start, {v['end']} V at end, lowest 1% of samples below {v['p1']} V"
              f" ({v['cells']} cells assumed)")
    land = r.get("landing")
    if land:
        what = (f"{land['bumps']} touchdown bump(s)" if land["reason"] == "touchdown bumps"
                else "the quad sitting armed on the ground")
        print(f"   landed with logging on: the log ends with {what}, {land['on_ground_s']} s on the ground."
              f"\n   Reviewed up to {land['cut_at_s']} s; the last {land['removed_s']} s are left out (--no-trim keeps them).")
    tune = r["tune"]
    print("\n-- Tune as logged" + (" (firmware default shown where the value differs)" if tune["defaults_known"]
                                   else " (firmware older than 2025.12: defaults not compared)"))
    for row in tune["rows"]:
        note = f"   [default {row['default']}]" if row.get("differs") else ""
        print(f"   {row['setting']} = {row['value']}{note}")
    if r["observations"]:
        print("\n-- What stands out (evidence to quote, not advice)")
        for text in r["observations"]:
            print(f"   * {text}")
    print("\n-- Throttle use and motor headroom (motor cap is %d%%)" % env["motor_cap_pct"])
    print("   throttle   time   a motor at the cap   a motor at the floor   cap and floor at once")
    for b in env["bands"]:
        print(f"   {b['throttle']:>8s}  {b['time_pct']:4.1f}%   {b['motor_at_cap_pct']:5.1f}%"
              f"               {b['motor_at_floor_pct']:5.1f}%                 {b['correction_clipped_pct']:5.1f}%")
    rpm = env.get("slowest_motor_rpm_below_15pct")
    if rpm:
        print(f"   slowest motor below 15% throttle: {rpm['median']:.0f} rpm on average,"
              f" under {rpm['lowest_5pct']:.0f} rpm for 5% of that time")
    print("\n-- Stick-still wobble (%g to %g Hz, deg/s RMS, setpoint under %g deg/s), D-term level and motor dither"
          % (WOBBLE_BAND_HZ + (STILL_DPS,)))
    print("   throttle   still   roll  pitch   yaw    D roll  D pitch   motor dither >150 Hz   distinct peak")
    for b in r["by_throttle"]:
        w, d = b["wobble_dps"], b["d_rms"]
        dither = f"{b['motor_dither_pct']:4.1f}% of range" if "motor_dither_pct" in b else "n/a at log rate"
        peaks = [f"{ax} {p['hz']} Hz (x{10 ** (p['db_over_trend'] / 20):.1f} above trend)"
                 for ax, p in b["peak"].items() if p]
        print(f"   {b['throttle']:>8s}  {b['still_seconds']:5.1f}s  {w['roll']:4.1f}   {w['pitch']:4.1f}  {w['yaw']:4.1f}"
              f"    {d['roll']:5.1f}%  {d['pitch']:5.1f}%   {dither:>15s}        {', '.join(peaks) or 'none'}")
    ups = r["throttle_ups"]
    print(f"\n-- Wobble after throttle-up from under {PUNCH_FROM_PCT:.0f}% (the propwash figure to track between flights)")
    if "ratio" in ups:
        rpm = f", slowest motor {ups['slowest_rpm_before']:.0f} rpm just before" if "slowest_rpm_before" in ups else ""
        print(f"   {ups['wobble_dps']} deg/s RMS in the half second after, against {ups['ordinary_dps']} deg/s in"
              f" ordinary stick-still flight (x{ups['ratio']})")
        print(f"   from {ups['usable']} of {ups['events']} throttle-ups (the rest had the sticks moving){rpm}")
    else:
        print(f"   not measured: {ups['usable']} of {ups['events']} throttle-ups had the sticks still"
              f" (need {MIN_PUNCHES})")
    print("\n-- Worst stick-still moments (sticks still for 0.3 s either side; single events, not a trend)")
    print("   time     axis   swing      at     throttle 0.3 s before -> now   a motor at the cap   lowest volts   slowest motor before")
    for m in r["worst_moments"]:
        volts = f"{m['vbat_min']} V" if m["vbat_min"] is not None else "n/a"
        rpm = f"{m['slowest_rpm_before']:.0f} rpm" if m.get("slowest_rpm_before") is not None else "n/a"
        print(f"   {m['t_s']:6.1f}s  {m['axis']:5s}  {m['swing_dps']:4d} deg/s  {m['hz']:3d} Hz"
              f"      {m['throttle_before_pct']:3d}% -> {m['throttle_pct']:3d}%                  {m['motor_at_cap_pct']:3d}%"
              f"              {volts:>7s}        {rpm}")
    print("\n-- Stick tracking (setpoint to gyro)")
    for ax, tr in r["tracking"].items():
        if tr is None:
            print(f"   {ax:5s}: too little stick activity")
        else:
            print(f"   {ax:5s}: lag {tr['lag_ms']} ms, error {tr['error_pct_of_setpoint']}% of setpoint,"
                  f" active {tr['active_pct']}% of the flight")
    for ax, loop in r["loop"].items():
        print(f"\n-- Loop estimate on {ax} (indicative: only a chirp log gives margins to rely on)")
        if "error" in loop:
            print(f"   not measured: {loop['error']}")
            continue
        print(f"   from {loop['windows']['still']} stick-still and {loop['windows']['active']} stick-active windows")
        if not loop.get("trusted", True):
            print(f"   NOT TRUSTWORTHY: {'; '.join(loop['distrust'])}."
                  "\n   Do not use this table or its what-if rows to rank changes.")
        print("   Hz   controller gain  phase lead  D phase   plant gain  plant phase  coherence")
        for c in loop["controller"]:
            flag = "" if c["coherence"] >= RELIABLE_COHERENCE else "  (weak)"
            print(f"   {c['hz']:3d}       {c['gain']:5.2f}        {c['phase_lead_deg']:4d}      {c['d_phase_deg']:4d}"
                  f"       {c['plant_gain']:6.3f}      {c['plant_phase_deg']:5d}       {c['coherence']:.2f}{flag}")
        print("   scenario                  throttle         D kept  crossover  phase margin  disturbance peak  D noise")
        for sc in loop["scenarios"]:
            for where, m in sc["at"].items():
                cross = f"{m['crossover_hz']:5.1f} Hz" if m.get("crossover_hz") else "   n/a  "
                pm = f"{m['phase_margin_deg']:4d} deg" if "phase_margin_deg" in m else "   n/a  "
                if m.get("confidence") == "low":
                    pm = pm.replace(" deg", "?deg")
                print(f"   {sc['label'][:24]:24s}  {where:14s}  {m['d_kept_pct']:4d}%   {cross}    {pm}"
                      f"      x{m['sensitivity_peak']:.2f} at {m['sensitivity_peak_hz']:.0f} Hz   x{m['d_noise_vs_now']:.2f}")
    print("\n   Reading the loop table: the controller columns are measured exactly; the plant is"
          "\n   estimated from stick movements and is the weak part. Phase margin under about 30 deg"
          "\n   tends to ring after a knock; the disturbance peak is how much the loop amplifies a"
          "\n   knock at its worst frequency (near 1.5 is comfortable, above 2 it rings). A '?' after"
          "\n   a phase margin, or a row marked weak, means too little stick energy there. The plant"
          "\n   is one average over the flight, so the 75% and full throttle rows assume the airframe"
          "\n   responds at high throttle as it does on average, which it may not. Use the scenario"
          "\n   rows to rank candidate changes against each other, not as absolute predictions.")


def _print_compare(old, new, log_old, log_new):
    print("\n== What changed between the logs (header settings)")
    rows = _settings_diff(log_old.sc, log_new.sc)
    if not rows:
        print("   no setting differs")
    for key, a, b in rows:
        print(f"   {key}: {a} -> {b}")
    print("\n== Before and after (old -> new)")
    ro, rn = old["envelope"]["sample_rate_hz"], new["envelope"]["sample_rate_hz"]
    if abs(ro - rn) > 0.1 * max(ro, rn):
        print(f"   Logging rate differs ({ro} -> {rn} Hz): motor dither and D-term level are not"
              "\n   comparable between these logs; wobble, lag and the throttle-up figure are.")
    uo, un = old["throttle_ups"], new["throttle_ups"]
    if "ratio" in uo and "ratio" in un:
        print(f"   wobble after throttle-up: {uo['wobble_dps']} -> {un['wobble_dps']} deg/s"
              f" (x{uo['ratio']} -> x{un['ratio']} of ordinary flight)")
    else:
        print("   wobble after throttle-up: not measured in both logs")
    po, pn = (e["envelope"].get("slowest_motor_rpm_below_15pct") for e in (old, new))
    if po and pn:
        print(f"   slowest motor below 15% throttle: {po['median']:.0f} -> {pn['median']:.0f} rpm on average")
    bo = {b["throttle"]: b for b in old["by_throttle"]}
    for b in new["by_throttle"]:
        o = bo.get(b["throttle"])
        if not o:
            continue
        parts = [f"{ax} {o['wobble_dps'][ax]} -> {b['wobble_dps'][ax]}" for ax in AXES[:2]]
        d = f"D roll {o['d_rms']['roll']}% -> {b['d_rms']['roll']}%"
        dith = ""
        if "motor_dither_pct" in o and "motor_dither_pct" in b:
            dith = f", motor dither {o['motor_dither_pct']}% -> {b['motor_dither_pct']}%"
        print(f"   {b['throttle']:>8s} wobble deg/s: {', '.join(parts)}; {d}{dith}")
    for name in (set(bo) - {b["throttle"] for b in new["by_throttle"]}):
        print(f"   {name:>8s} wobble: not measured in the new log (under 2 s of stick-still flight there)")
    for name in ({b["throttle"] for b in new["by_throttle"]} - set(bo)):
        print(f"   {name:>8s} wobble: not measured in the old log (under 2 s of stick-still flight there)")
    for ax in AXES:
        o, n = old["tracking"].get(ax), new["tracking"].get(ax)
        if o and n:
            print(f"   {ax} lag {o['lag_ms']} -> {n['lag_ms']} ms, tracking error "
                  f"{o['error_pct_of_setpoint']} -> {n['error_pct_of_setpoint']}%")
    for ax in AXES[:2]:
        lo, ln = old["loop"].get(ax, {}), new["loop"].get(ax, {})
        if "scenarios" in lo and "scenarios" in ln:
            if not (lo.get("trusted", True) and ln.get("trusted", True)):
                which = "new" if not ln.get("trusted", True) else "old"
                print(f"   {ax} loop estimate: not compared (not trustworthy in the {which} log)")
                continue
            for where in ("hover", "75% throttle", "full throttle"):
                a, b = lo["scenarios"][0]["at"][where], ln["scenarios"][0]["at"][where]
                weak = "low" in (a.get("confidence"), b.get("confidence"))
                print(f"   {ax} {where}: phase margin {a.get('phase_margin_deg', 'n/a')} -> "
                      f"{b.get('phase_margin_deg', 'n/a')} deg, disturbance peak x{a['sensitivity_peak']} -> x{b['sensitivity_peak']}"
                      + ("  (weakly measured in one log: do not read a trend into it)" if weak else ""))
    print("\n   Flights differ (wind, pack, how hard it was flown): treat a change under about 15%"
          "\n   in wobble as no change unless it repeats.")


def main():
    ap = argparse.ArgumentParser(description="Tuning evidence from an ordinary Betaflight blackbox log")
    ap.add_argument("input", help=".bbl/.bfl log to review")
    ap.add_argument("--compare", metavar="OLDER", help="earlier log to compare against")
    ap.add_argument("--whatif", action="append", default=[], metavar="K=V[,K=V]",
                    help="predict a candidate change (repeatable)")
    ap.add_argument("--session", type=int, default=None, metavar="N")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--event", type=float, metavar="SECONDS",
                    help="print raw traces around one moment (time as in the worst moments table)")
    ap.add_argument("--axis", choices=AXES, default="roll", help="axis for --event (default roll)")
    ap.add_argument("--span", type=float, default=0.4, metavar="SECONDS",
                    help="half-width of the --event window (default 0.4)")
    ap.add_argument("--no-trim", action="store_true",
                    help="keep a landed tail (touchdown bumps, time armed on the ground)")
    args = ap.parse_args()

    log = Log(args.input, args.session, trim=not args.no_trim and args.event is None)
    if args.event is not None:
        ev = event_window(log, args.event, AXES.index(args.axis), args.span)
        if args.json:
            print(json.dumps(ev, indent=2))
        else:
            _print_event(ev)
        return
    result = review(log, args.whatif)
    older = older_log = None
    if args.compare:
        older_log = Log(args.compare, trim=not args.no_trim)
        older = review(older_log, [])
    if args.json:
        doc = {"review": result}
        if older:
            doc["older"] = older
            doc["settings_changed"] = [
                {"key": k, "old": a, "new": b} for k, a, b in _settings_diff(older_log.sc, log.sc)]
        print(json.dumps(doc, indent=2, default=str))
        return
    _print_review(result)
    if older:
        _print_compare(older, result, older_log, log)


if __name__ == "__main__":
    main()
