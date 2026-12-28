# PID, Filter & Rates Tuning Guide

Use this file when the user asks for tuning advice — PIDs, filters, rates, feedforward. Diagnosis comes first; only recommend changes when the symptom is clear.

> **Target version**: Betaflight 2025.12 and 2026.6. Freestyle baseline values are for a 5" quad and do not transfer to other sizes.
>
> Before recommending a change, read `tuning-explainers.md` (what each setting does and costs) and present it with the recommendation card in `blackbox-tuning.md`. When the pilot has a blackbox log, follow the session method in `blackbox-tuning.md`: one change per flight, chosen from evidence.

## Table of contents

1. [Tuning order](#tuning-order)
2. [VBat sag compensation](#vbat-sag-compensation)
3. [PID tuning](#pid-tuning)
4. [TPA](#tpa)
5. [Anti-gravity](#anti-gravity)
6. [iterm_relax](#iterm_relax)
7. [Dynamic idle](#dynamic-idle)
8. [Filter tuning](#filter-tuning)
9. [Rates tuning](#rates-tuning)
10. [Feedforward](#feedforward)
11. [RC smoothing](#rc-smoothing)
12. [Freestyle baseline (5")](#freestyle-baseline-5)
13. [Symptom map](#symptom-map)

## Tuning order

For freestyle, the official order is:

1. Mechanical: balanced props, tight motors, no vibration source
2. **VBat sag compensation** (before any PID work — ensures consistent feel throughout battery)
3. **PID**: start with D, then P proportionally; leave I for last
4. **Feedforward**
5. **Dynamic D** (disable for consistency, or tune ceiling for racing)
6. **TPA** (only if high-throttle oscillations remain after PID)
7. **iterm_relax**
8. **Anti-gravity**
9. **Dynamic idle**
10. **RC smoothing**
11. **Filters last** (open up only after PID/FF work; filter lag interacts with PID gain)

For racing/general use, a simpler order works: stock PIDs → rates → FF → P → D → I → filters.

## VBat sag compensation

Gives a consistent throttle and PID feel through the battery pack. It works by holding power back on a full pack (about 17% of motor range at 100, about 12% at 70) and releasing it as voltage falls. Default is 0 (off), CLI range 0 to 150.

```
set vbat_sag_lpf_period = 200   # Tenths of a second; smooths the voltage over about 3 s (default 2)
set vbat_sag_compensation = 60  # Range 40–70 for freestyle; 90 for very consistent feel
```

⚠️ At high values the quad keeps its full-pack feel until the cells are nearly empty, so the pilot loses sag as a cue to land and can over-discharge the pack. Stay ≤ 70 for freestyle, ≤ 90 as an upper limit, and watch the voltage readout.

## PID tuning

### What each term does

- **P (Proportional)**: how hard the FC corrects toward the setpoint. Too low = soft/mushy; too high = high-frequency oscillation on hard cornering.
- **I (Integral)**: holds the craft at setpoint under sustained load (wind, payload). Too low = drift; too high = bounce-back when stopping a maneuver.
- **D / Derivative**: base damping in smooth flight, opposes change. Too low = bouncy/overshoot; too high = hot motors, propwash worse, noise.
- **D_max**: peak D value. D rises from the base toward D_max on fast stick movement (`d_max_advance`) and, if `d_max_gain` is above 0, on fast movement of the quad itself. On 2026.6 `d_max_gain` defaults to 0, so a disturbance with the sticks still gets base D only. Set `d_max_roll = d_roll` (equal) to disable dynamic D and get a fixed D value (recommended for freestyle consistency).
- **F (Feedforward)**: anticipates stick input, drives output ahead of P. It does not affect loop stability, but it passes link noise and thumb shake to the motors. Too high = twitchy/overshoot on stick inputs.

In 2025.12 and later: `d_roll` = base D, `d_max_roll` = peak D. On 4.2 to 4.5 the base is `d_min_roll` and `d_roll` is the peak. Check the firmware version before writing D values, and do not paste PID diffs between versions.

### How to bump

Change one thing at a time, fly a quick test, compare. Yaw last. A step of 10 to 25 percent is large enough to feel; ±5 points is the smallest worth flying. To compare two variants on the same day, put each in its own PID profile and fly one pack on each.

## TPA

Throttle PID Attenuation reduces D (and P as well in `tpa_mode = PD`) above a throttle threshold, because noise and motor response both rise with RPM. The default mode cuts D only. Defaults are `tpa_rate = 65` and `tpa_breakpoint = 1350`: D is untouched up to 35% throttle and falls to 35% of its value at full throttle.

```
set tpa_rate = 45         # Percent removed at full throttle, integer 0 to 100 (40 to 50 for 5" freestyle)
set tpa_breakpoint = 1650 # Throttle value where reduction begins (1600 to 1750 for 5" freestyle)
```

A lower `tpa_rate` keeps more damping at high throttle at the cost of more D noise there. If stick-still wobble grows with throttle, TPA is the first place to look. `tpa_rate` changes nothing below the breakpoint (a separate low-throttle cut, `tpa_low_rate`, acts below 5% throttle until throttle is first raised).

`thrust_linear` acts on the same problem from the other side: it strengthens corrections at low motor output and weakens them at high output.

```
set thrust_linear = 20    # Corrections about 1.24x near idle and 0.84x near full output
```

## Anti-gravity

Temporarily boosts I and P on roll and pitch during rapid throttle changes (punch, powerloop) to prevent attitude shift.

```
set anti_gravity_gain = 80   # Default on 2026.6; CLI range 0 to 250, 0 = off
```

Higher values = more boost during throttle punches and chops. Increase if the craft pitches or rolls during fast throttle transitions; too high and it can wobble during them.

## iterm_relax

Suppresses I accumulation during fast stick inputs to prevent bounce-back on flip exits.

```
set iterm_relax = RPY                # Apply to all axes
set iterm_relax_type = SETPOINT      # Recommended
set iterm_relax_cutoff = 15          # Lower = more relax. Ranges by build:
                                     #   Racing: 30–40
                                     #   Freestyle 5": 15
                                     #   7"+: 10
                                     #   X-Class: 3–5
```

If bounce-back persists, lower `iterm_relax_cutoff` before touching I.

## Dynamic idle

Holds the slowest motor at or above a target RPM in place of a fixed idle floor, to prevent desyncs and improve low-throttle response. Requires bidirectional DSHOT. Off by default (`dyn_idle_min_rpm = 0`).

```
set dshot_bidir = ON
set motor_poles = 14          # Verify against your motor spec (critical for RPM filter and dynamic idle)
set dyn_idle_min_rpm = 35     # Hundreds of RPM (35 = 3500 RPM). 30 to 40 is the official figure for a 5" quad
```

Higher values give quicker spool-up and better stability at zero throttle, at the cost of weaker braking, a floatier feel and less inverted hang time. There is no sourced value for other prop sizes: step by 5 to 10 and judge from the log and the feel.

## Filter tuning

Two filter chains: **gyro** (raw sensor) and **D-term** (after D calculation). Both have lowpass and notch options.

### Gyro lowpass

The filter types are PT1, BIQUAD, PT2 and PT3; PT1 is the default and the lightest on delay. With RPM filtering active, the gyro LPF can be set very high (or disabled at 0) because the RPM notches handle motor-frequency noise.

```
set gyro_lpf1_static_hz = 250    # Ignored while gyro_lpf1_dyn_min_hz is above 0
set gyro_lpf1_dyn_min_hz = 250
set gyro_lpf1_dyn_max_hz = 500
set gyro_lpf2_static_hz = 500    # Light anti-aliasing
```

### D-term lowpass

Firmware defaults are a dynamic filter from 75 to 150 Hz plus a second filter at 150 Hz. Higher cutoffs let D act with less delay but pass more noise to the motors.

```
set dterm_lpf1_dyn_min_hz = 100   # Lighter than default: only with measured noise headroom
set dterm_lpf1_dyn_max_hz = 200
```

⚠️ Do not go lighter than the defaults unless a log shows low D-term noise and the motors come down cool. Too little D-term filtering can overheat motors.

### Dynamic notch

Tracks frame resonances and motor harmonics not covered by the RPM filter.

```
set dyn_notch_count = 1     # Start with 1 for a clean 5" freestyle build
set dyn_notch_q = 250       # Higher Q = narrower notch
set dyn_notch_min_hz = 100  # Default 100, range 20 to 250
```

If motors run hot or audio shows high-frequency whine, tighten the gyro and D-term lowpass filters (lower their `dyn_max_hz`). If the craft feels laggy on a clean build, open them (raise `dyn_min_hz`). These apply to the lowpass settings above, not to the dynamic notch.

### RPM filter

Requires bidirectional DSHOT. Tracks motor frequencies precisely.

```
set dshot_bidir = ON
set motor_poles = 14              # Check your motor spec — wrong value → wrong filter frequencies
set rpm_filter_min_hz = 100       # Default
set rpm_filter_fade_range_hz = 50 # Default: notches fade in between 100 and 150 Hz
```

⚠️ `motor_poles` is critical. Most 5" motors have 14 magnets; verify on your specific motor.

## Rates tuning

Rates control rotation speed per stick deflection — not a PID issue. Don't tune PIDs to fix a rates problem.

Use `rates_type = ACTUAL` for predictability (default in 2025.12):

| Style | center_sensitivity | max_rate | expo | Max (°/s) |
|-------|--------------------|----------|------|-----------|
| Beginner | 50 | 500 | 0 | ~500 |
| Freestyle | 70 | 700 | 40 | ~700 |
| Racing | 85 | 900 | 30 | ~900 |
| Cinematic | 40 | 400 | 60 | ~400 |

Default in 2025.12: center_sensitivity=70, max=670°/s.

## Feedforward

FF makes the craft follow stick inputs without lag — the FC predicts where the setpoint is going.

```
set feedforward_transition = 0       # 0 = full FF everywhere (general/racing)
                                     # 90 to 100 for freestyle (smooth center, full FF at edge); integer 0 to 100
set feedforward_averaging = 2_POINT  # OFF, 2_POINT, 3_POINT, 4_POINT
set feedforward_smooth_factor = 65   # Default; range 0 to 95, higher = smoother
set feedforward_jitter_factor = 7    # Default; range 0 to 20, higher = less FF on small slow stick moves
set feedforward_boost = 15           # Extra kick on stick acceleration
```

For freestyle: set `f_roll`, `f_pitch`, `f_yaw` to 90–100. For general use, bump from stock +20 if response feels laggy.

⚠️ More feedforward makes the quad follow the sticks more closely, including link noise and thumb shake: it feels twitchier. To find out whether twitches come from feedforward, fly once with F at zero.

⚠️ `feedforward_jitter_factor` and `feedforward_smooth_factor` serve overlapping purposes; do not use both at high values simultaneously.

## RC smoothing

Reduces step noise from the RC link. `rc_smoothing` is an ON/OFF switch; the amount is set by `rc_smoothing_auto_factor` (default 30, CLI range 0 to 250). The filter cutoff in auto mode is `link rate x 1.5 / (1 + auto_factor / 10)`, so the same factor gives a lower cutoff on a slower link.

```
set rc_smoothing_auto_factor = 20      # Sharper than default; 60 and above for cinematic work

# For cinematic / HD stabilizer:
set rc_smoothing_setpoint_cutoff = 10  # Manual cutoff in Hz; 0 = auto
```

A higher factor is smoother and adds stick delay. A lower one is sharper and lets more link noise through, which feels twitchier. On 2026.6 feedforward shares the setpoint cutoff and has no cutoff setting of its own.

## Freestyle baseline (5")

Starting point for a 5" freestyle build with RPM filter and bidirectional DSHOT:

```
# Sag
set vbat_sag_lpf_period = 200
set vbat_sag_compensation = 60

# PIDs
set p_roll = 65
set i_roll = 95
set d_roll = 45
set d_max_roll = 45        # Equal to d_roll = dynamic D disabled
set p_pitch = 65
set i_pitch = 95
set d_pitch = 45
set d_max_pitch = 45
set p_yaw = 35
set i_yaw = 95
set d_yaw = 0

# FF
set f_roll = 95
set f_pitch = 95
set f_yaw = 95
set feedforward_transition = 95  # Percent of stick travel, integer

# TPA
set tpa_rate = 45
set tpa_breakpoint = 1650

# Anti-gravity
set anti_gravity_gain = 80       # Firmware default on 2026.6

# Iterm relax
set iterm_relax = RPY
set iterm_relax_type = SETPOINT
set iterm_relax_cutoff = 15

# Dynamic idle
set dyn_idle_min_rpm = 35

# RC smoothing
set rc_smoothing_auto_factor = 20
```

These are starting points for a 5" quad, not final values, and they do not transfer to other sizes. Always fly with stock PIDs first and verify the build is mechanically sound.

## Symptom map

| Symptom | Most likely cause |
|---------|-------------------|
| High-frequency shake on hard cornering | P too high → lower P 5 |
| Slow, soft, mushy | P too low or FF too low → raise FF first |
| Hot motors, especially after a flight | D too high or filters too open → tighten D-term filter, lower D 5 |
| Bounce-back when stopping a flip | I too high or `iterm_relax_cutoff` too high → lower relax cutoff first |
| Propwash on descent | Too little damping at low throttle → raise D if the log shows noise headroom; on 2026.6 consider `d_max_gain` above 0; consider `dyn_idle_min_rpm` or `thrust_linear`. TPA does not act here. Opening the D-term filter is a last resort (see the warning above) |
| Twitchy on stick inputs | FF too high or RC smoothing too low → lower F 20, or raise `rc_smoothing_auto_factor` |
| Drift in wind | I too low → raise I 10 |
| Yaw spin-out on punchout | yaw I too low → raise i_yaw 20 |
| Attitude shift during throttle punch | Anti-gravity too low → raise anti_gravity_gain |
| Wobble only at high throttle | TPA removes too much D there (default `tpa_rate` 65) → lower `tpa_rate` by 15 to 30. If it is fast, fine buzzing instead, there is too much D or P at high throttle → raise `tpa_rate` |
| Desyncs at low throttle | Dynamic idle not configured → enable bidirDSHOT + `dyn_idle_min_rpm` |
| Jello in video, FPV looks clean | Soft camera mount — not a tune issue |
| Jello in FPV AND camera | Real vibration → mechanical issue, balance props, check motor bell |

## Step response analysis (`scripts/step_response.py`)

Closed-loop system identification (setpoint → gyro) via Welch's cross-spectral method: rise time, overshoot, settling time, delay, per-axis diagnosis.

```
python -m scripts.step_response <log.bbl>                        # text report, all axes
python -m scripts.step_response <log.bbl> --axis roll            # single axis
python -m scripts.step_response <log.bbl> --bandpass --active-only   # best coherence (recommended)
python -m scripts.step_response <log.bbl> --plot                 # step response + coherence figure
python -m scripts.step_response <log.bbl> --json                 # machine-readable
python -m scripts.step_response <log.bbl> --csv curves.csv       # export response curves
python -m scripts.step_response <log.bbl> --nperseg 2048         # larger Welch window
python -m scripts.step_response <decoded.csv>                    # from analyze_blackbox --csv
```

**Signal quality flags** (improve coherence on noisy logs):
- `--bandpass` — Butterworth 4th-order 5–80 Hz before Welch; removes DC drift and motor-frequency noise
- `--active-only` — keeps only frames around fast stick inputs; drops hovering noise and propwash
- `--nperseg N` — override Welch window size (default: auto ~64 ms, power of 2)

**Always use `--bandpass --active-only`** for identification flights with deliberate step inputs. On a typical log this raises coherence from ~0.1 to 0.65–0.80+.

**Coherence warning**: the script reports a coherence value per axis (5–80 Hz band). Coherence < 0.5 on a freestyle or racing log is **normal and expected** — the gyro is driven by many things other than the setpoint (vibrations, propwash, non-linear PID terms like D_max and anti-gravity). The metrics stay indicative but not precise. For reliable coherence (> 0.7) the user needs a **dedicated identification flight**: deliberate full-stick → neutral → full-stick inputs, repeated 3–5 times per axis, with no other maneuvers. Always mention this when presenting step response results from a freestyle or racing log.
