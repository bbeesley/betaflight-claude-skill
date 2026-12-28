# Betaflight `set` Parameters Reference

Most-used `set` parameters with safe ranges, defaults, and notes. Read this when the user asks about a specific parameter or you need to recommend safe values.

> **Target**: Betaflight 2025.12 and 2026.6. Defaults and CLI ranges below were read from the 2026.6.2 firmware source and from a board running it; where 2025.12 differs it is noted. Defaults move between releases: `get <name>` on the board prints the current value, allowed range and default, and is the authority. Parameter names changed significantly from 4.5.x, see `version-changes.md`.
>
> For what each tuning setting does, what it costs and how to explain it to a pilot, read `tuning-explainers.md`.

## Table of contents

1. [PID controller](#pid-controller)
2. [TPA, anti-gravity and I-term](#tpa-anti-gravity-and-i-term)
3. [Feedforward](#feedforward)
4. [Gyro filters](#gyro-filters)
5. [D-term filters](#d-term-filters)
6. [Dynamic notch](#dynamic-notch)
7. [Rates](#rates)
8. [RC smoothing](#rc-smoothing)
9. [Motor & ESC](#motor--esc)
10. [Dynamic idle](#dynamic-idle)
11. [Battery and thrust](#battery-and-thrust)
12. [RPM filter](#rpm-filter)
13. [Failsafe](#failsafe)
14. [OSD & telemetry](#osd--telemetry)

## PID controller

CLI range for every P, I and D gain is 0 to 250, and 0 to 1000 for F. The safe range is the band to stay inside without flagging the value to the user.

| Parameter | Default | Safe range | Notes |
|-----------|---------|------------|-------|
| `p_pitch` | 47 | 30 to 70 | Higher = more responsive, oscillation risk |
| `i_pitch` | 84 | 60 to 120 | Hold under load; too high = bounce-back |
| `d_pitch` | 34 | 20 to 60 | Base D (damping in smooth flight) |
| `d_max_pitch` | 46 | ≥ d_pitch | Peak D; set equal to d_pitch for a constant D |
| `f_pitch` | 125 | 0 to 180 | Feedforward; less stick lag, passes link noise to the motors |
| `p_roll` | 45 | 30 to 70 | Often slightly lower than pitch |
| `i_roll` | 80 | 60 to 120 | |
| `d_roll` | 30 | 20 to 55 | Base D |
| `d_max_roll` | 40 | ≥ d_roll | Peak D; set equal to d_roll for a constant D |
| `f_roll` | 120 | 0 to 180 | |
| `p_yaw` | 45 | 30 to 80 | Yaw can take more P |
| `i_yaw` | 80 | 60 to 150 | |
| `d_yaw` | 0 | 0 to 15 | Usually 0; small D can help spin recovery |
| `d_max_yaw` | 0 | 0 to 15 | |
| `f_yaw` | 120 | 0 to 180 | |
| `d_max_gain` | 0 (37 on 2025.12) | 0 to 60 | How readily quad movement raises D toward d_max. CLI range 0 to 100 |
| `d_max_advance` | 35 (20 on 2025.12) | 0 to 200 | How readily stick movement raises D toward d_max |

⚠️ In 2025.12 and later: `d_roll` = base D, `d_max_roll` = peak. On 4.2 to 4.5 the base is `d_min_roll` and `d_roll` is the peak. Check the firmware version before writing any D value, and do not cross-paste PID diffs.

⚠️ A `d_max` set below `d` is reset to 0 when the config is validated.

## TPA, anti-gravity and I-term

| Parameter | Default | CLI range | Notes |
|-----------|---------|-----------|-------|
| `tpa_mode` | `D` | `PD` `D` | Which terms are cut. `PDS` exists on wing builds only |
| `tpa_rate` | 65 | 0 to 100 | Percent of D removed at full throttle. An integer, not a fraction |
| `tpa_breakpoint` | 1350 | 1000 to 2000 | Throttle where the cut starts (1350 = 35%) |
| `tpa_low_rate` | 20 | 0 to 100 | Cut near zero throttle, before first throttle-up only |
| `tpa_low_breakpoint` | 1050 | 1000 to 2000 | |
| `tpa_low_always` | `OFF` | `OFF` `ON` | ON applies the low cut on every throttle chop |
| `anti_gravity_gain` | 80 | 0 to 250 | I and P boost during fast throttle changes; 0 = off |
| `anti_gravity_cutoff_hz` | 5 | 2 to 50 | |
| `anti_gravity_p_gain` | 100 | 0 to 250 | |
| `iterm_relax` | `RP` | `OFF` `RP` `RPY` `RP_INC` `RPY_INC` | |
| `iterm_relax_type` | `SETPOINT` | `GYRO` `SETPOINT` | |
| `iterm_relax_cutoff` | 15 | 1 to 50 | Lower = I suppressed for longer around stick moves |
| `iterm_windup` | 80 | 20 to 100 | Cap on I as percent of `pidsum_limit` |
| `pidsum_limit` | 500 | 100 to 1000 | `pidsum_limit_yaw` is 400 |

`tpa_curve_*` and `tpa_speed_*` are wing features; leave them alone on a multirotor.

## Feedforward

| Parameter | Default | CLI range | Notes |
|-----------|---------|-----------|-------|
| `feedforward_transition` | 0 | 0 to 100 | Percent of stick travel below which F is scaled down; 0 = off |
| `feedforward_averaging` | `2_POINT` | `OFF` `2_POINT` `3_POINT` `4_POINT` | |
| `feedforward_smooth_factor` | 65 | 0 to 95 | Higher = smoother, slightly more delay |
| `feedforward_jitter_factor` | 7 | 0 to 20 | Higher = less F on small, slow stick movements |
| `feedforward_boost` | 15 | 0 to 50 | Extra push on stick acceleration (roll and pitch) |
| `feedforward_max_rate_limit` | 90 | 0 to 200 | Trims F near maximum rate to limit overshoot |
| `feedforward_yaw_hold_gain` | 15 | 0 to 100 | |
| `feedforward_yaw_hold_time` | 100 | 10 to 250 | ms |

## Gyro filters

| Parameter | Default | Range | Notes |
|-----------|---------|-------|-------|
| `gyro_lpf1_type` | `PT1` | `PT1` `PT2` `PT3` `BIQUAD` | PT2 for Bosch (BMI270) gyros; PT1 elsewhere |
| `gyro_lpf1_static_hz` | 250 | 0 to 1000 | 0 = disabled; ignored while `gyro_lpf1_dyn_min_hz` is above 0 |
| `gyro_lpf1_dyn_min_hz` | 250 | 0 to 1000 (usual 150 to 400) | Cutoff at zero throttle; 0 turns the dynamic filter off |
| `gyro_lpf1_dyn_max_hz` | 500 | 0 to 1000 (usual 300 to 1000) | Cutoff at full throttle |
| `gyro_lpf1_dyn_expo` | 5 | 0 to 10 | Curve of the dynamic range |
| `gyro_lpf2_type` | `PT1` | `PT1` `PT2` `PT3` `BIQUAD` | Light anti-aliasing stage |
| `gyro_lpf2_static_hz` | 500 | 0 to 1000 | Runs on every gyro sample; 0 = samples are averaged instead |
| `gyro_notch1_hz` | 0 | 0 to 1000 | Static notch 1 centre; 0 = disabled |
| `gyro_notch1_cutoff` | 0 | 0 to 1000 | Static notch 1 bandwidth |
| `gyro_notch2_hz` | 0 | 0 to 1000 | Static notch 2 centre |
| `gyro_notch2_cutoff` | 0 | 0 to 1000 | Static notch 2 bandwidth |

⚠️ More filtering = more lag = worse handling. Don't over-filter to mask a mechanical problem.

## D-term filters

| Parameter | Default | Range | Notes |
|-----------|---------|-------|-------|
| `dterm_lpf1_type` | `PT1` | `PT1` `PT2` `PT3` `BIQUAD` | |
| `dterm_lpf1_static_hz` | 75 | 0 to 1000 | Ignored while `dterm_lpf1_dyn_min_hz` is above 0 |
| `dterm_lpf1_dyn_min_hz` | 75 | 0 to 1000 (usual 50 to 150) | Cutoff at zero throttle; 0 turns the dynamic filter off |
| `dterm_lpf1_dyn_max_hz` | 150 | 0 to 1000 (usual 100 to 300) | Cutoff at full throttle |
| `dterm_lpf1_dyn_expo` | 5 | 0 to 10 | |
| `dterm_lpf2_type` | `PT1` | `PT1` `PT2` `PT3` `BIQUAD` | Second D-term filter stage |
| `dterm_lpf2_static_hz` | 150 | 0 to 1000 | 0 = disabled |
| `dterm_notch_hz` | 0 | 0 to 1000 | Static D-term notch centre |
| `dterm_notch_cutoff` | 0 | 0 to 1000 | Static D-term notch bandwidth |
| `yaw_lowpass_hz` | 100 | 0 to 500 | Lowpass on the yaw P term; 0 = disabled |
| `simplified_dterm_filter_multiplier` | 100 | 10 to 200 | Percent of the default cutoffs, applied when the sliders are applied |

⚠️ Do not recommend lighter D-term filtering than these defaults unless a log shows noise headroom. See `tuning-explainers.md`.

## Dynamic notch

Tracks noise peaks — complements the RPM filter for frame resonances.

| Parameter | Default | Range | Notes |
|-----------|---------|-------|-------|
| `dyn_notch_count` | 3 | 0 to 7 | 0 = disabled; 1 often enough with RPM filter |
| `dyn_notch_q` | 300 | 1 to 1000 | Width; lower = wider = more attenuation |
| `dyn_notch_min_hz` | 100 | 20 to 250 | Lowest frequency a notch may track |
| `dyn_notch_max_hz` | 600 | 200 to 1000 | Ceiling for notch tracking |

For builds without bidirectional DSHOT: `count = 5`, `q = 250`.

## Rates

| Parameter | Default | Notes |
|-----------|---------|-------|
| `rates_type` | `ACTUAL` | `ACTUAL` `BETAFLIGHT` `RACEFLIGHT` `KISS` `QUICK` |
| `roll_rc_rate` | 7 | ACTUAL: center sensitivity (×10 °/s) |
| `roll_expo` | 0 | Curve (0 to 100) |
| `roll_srate` | 67 | ACTUAL: max rate above center (×10 °/s) |

Mirror for `pitch_*` and `yaw_*`. Default 2025.12: center sensitivity 70, max ~670 °/s.

## RC smoothing

| Parameter | Default | Notes |
|-----------|---------|-------|
| `rc_smoothing` | `ON` | Master switch |
| `rc_smoothing_auto_factor` | 30 | CLI range 0 to 250; lower = sharper stick feel, higher = smoother with more delay (90 and above for cinematic flying) |
| `rc_smoothing_auto_factor_throttle` | 30 | Same, for throttle |
| `rc_smoothing_setpoint_cutoff` | 0 | Hz, 0 to 255; 0 = auto |
| `rc_smoothing_throttle_cutoff` | 0 | Hz, 0 to 255; 0 = auto |

In auto mode the cutoff is `link rate x 1.5 / (1 + auto_factor / 10)`, never below 15 Hz. On 2026.6 feedforward has no cutoff of its own and shares the setpoint cutoff. `feedforward_smooth_factor` also affects smoothness.

## Motor & ESC

| Parameter | Default | Notes |
|-----------|---------|-------|
| `motor_pwm_protocol` | `DSHOT600` | DSHOT300 for BMI270 at 3.2 kHz; DSHOT600 for 8 kHz |
| `dshot_bidir` | `OFF` | Required for RPM filter; needs ESC firmware support |
| `dshot_burst` | `OFF` | `OFF` `ON` `AUTO`; only on targets built with burst DShot |
| `motor_poles` | 14 | Verify on your motor — critical for RPM filter accuracy |
| `motor_kv` | 1960 | Not used by dynamic idle, which reads RPM telemetry |
| `motor_idle` | 550 | Fixed idle floor in hundredths of a percent (550 = 5.5%), range 0 to 2000. With dynamic idle on it only caps the idle increase before take-off |
| `motor_output_limit` | 100 | Range 1 to 100. Lowers the top of the motor range; throttle and PID corrections are both rescaled, so gains act about 10% weaker at 90 |
| `min_command` | 1000 | Minimum PWM output |
| `max_throttle` | 2000 | Maximum PWM output |

⚠️ Bidirectional DSHOT requires BLHeli_32 ≥16.7, AM32, or BlueJay.

## Dynamic idle

Requires `dshot_bidir = ON`. Off by default.

| Parameter | Default | CLI range | Notes |
|-----------|---------|-----------|-------|
| `dyn_idle_min_rpm` | 0 | 0 to 200 | Hundreds of RPM (30 = 3000 RPM); 0 = off. Official figure for a 5 inch quad is 30 to 40; no sourced value for other sizes |
| `dyn_idle_p_gain` | 50 | 1 to 250 | |
| `dyn_idle_i_gain` | 50 | 1 to 250 | |
| `dyn_idle_d_gain` | 50 | 0 to 250 | |
| `dyn_idle_max_increase` | 150 | 10 to 255 | Tenths of a percent of motor range (150 = 15%) |

## Battery and thrust

| Parameter | Default | CLI range | Notes |
|-----------|---------|-----------|-------|
| `vbat_sag_compensation` | 0 | 0 to 150 | Percent. Holds power back on a full pack so the feel stays even as voltage falls; about 17% of motor range at 100 on full cells |
| `vbat_sag_lpf_period` | 2 | 1 to 255 | Tenths of a second |
| `thrust_linear` | 0 | 0 to 150 | Percent. Strengthens corrections at low motor output and weakens them at high output |
| `throttle_boost` | 5 | 0 to 100 | Short kick on fast throttle movement |
| `throttle_boost_cutoff` | 15 | 5 to 50 | Hz |

## RPM filter

Requires `dshot_bidir = ON`. Tracks motor noise precisely.

| Parameter | Default | Notes |
|-----------|---------|-------|
| `rpm_filter_harmonics` | 3 | Number of motor harmonics to filter (0 to 3; 0 = off) |
| `rpm_filter_weights` | `100,100,100` | Per-harmonic notch depth in percent |
| `rpm_filter_q` | 500 | Notch width; higher = narrower (250 to 3000) |
| `rpm_filter_min_hz` | 100 | Notches below this are off (30 to 200) |
| `rpm_filter_fade_range_hz` | 50 | Notches fade in over this range above the minimum |
| `rpm_filter_lpf_hz` | 150 | Smoothing of each motor's reported frequency (100 to 500) |

A wrong `motor_poles` puts every notch at the wrong frequency by the ratio of true to configured poles.

## Failsafe

| Parameter | Default | Notes |
|-----------|---------|-------|
| `failsafe_procedure` | `DROP` | `DROP` `AUTO-LAND` `GPS-RESCUE` |
| `failsafe_delay` | 4 | Tenths of seconds before Stage 2 (4 = 0.4 s) |
| `failsafe_landing_time` | 10 | Tenths of seconds for auto-land before disarm (was `failsafe_off_delay` in 4.5.x) |
| `failsafe_throttle` | 1000 | Throttle value during auto-land / GPS rescue approach |
| `failsafe_recovery_delay` | 20 | Tenths of seconds of clean signal before recovery |
| `failsafe_throttle_low_delay` | 100 | Tenths of seconds at low throttle = disarm |
| `failsafe_stick_threshold` | 30 | Stick movement required for recovery |

**Never disable failsafe.** `GPS-RESCUE` only if GPS is properly configured and home point is set.

## OSD & telemetry

OSD element positions are packed coordinates — always set through Configurator GUI, not CLI:

```
set osd_rssi_pos = 2400   # Packed x/y coordinate — don't edit by hand
```

The `diff` output includes all non-default OSD positions. To reset OSD layout: `defaults nosave` on OSD lines only, or use the GUI reset button.
