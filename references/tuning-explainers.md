# Tuning settings explained

Read this before recommending a change to any setting below. It gives what the pilot needs to decide: what the setting is, what the firmware does with it, what moves when it is raised or lowered, what it costs, and how to see its effect in a log. Use it to fill the recommendation card in `blackbox-tuning.md`.

> **Where the facts come from.** "Mechanism" lines were read from the Betaflight firmware source at tag 2026.6.2 (`pid.c`, `pid_init.c`, `mixer.c`, `rc.c`, `gyro.c`, `rpm_filter.c`, `dyn_notch_filter.c`, `settings.c`). Defaults and ranges were also read back from a flight controller running 2026.6.2. "Expected feel" lines are what the mechanism implies or what Betaflight's own guides report; they are not measurements of the pilot's quad. Say which is which when you quote them.

> **Defaults move between releases.** Before proposing a value, read the live setting: `get <name>` in the CLI prints the current value, the allowed range and the default for the firmware on that board. Trust that over any table, including this one. Known moves: `d_max_gain` is 37 on 2025.12 and 0 on 2026.6; `d_max_advance` is 20 on 2025.12 and 35 on 2026.6.

> **No source gives numbers for small quads.** Published tuning values are for 5 inch quads on 4S to 6S. Nothing sourced exists for 2 to 3 inch quads on 1S or 2S. Step sizes in this file are working rules for finding a difference the pilot can feel, not target values.

## Contents

1. [One-line glosses](#one-line-glosses)
2. [P, I and D](#p-i-and-d)
3. [D max (dynamic D)](#d-max-dynamic-d)
4. [TPA](#tpa)
5. [D-term lowpass filters](#d-term-lowpass-filters)
6. [Gyro lowpass filters](#gyro-lowpass-filters)
7. [RPM filter and dynamic notch](#rpm-filter-and-dynamic-notch)
8. [Dynamic idle and motor idle](#dynamic-idle-and-motor-idle)
9. [Feedforward](#feedforward)
10. [RC smoothing](#rc-smoothing)
11. [I-term relax and I-term windup](#i-term-relax-and-i-term-windup)
12. [Anti-gravity](#anti-gravity)
13. [Battery sag compensation](#battery-sag-compensation)
14. [Thrust linearisation](#thrust-linearisation)
15. [Motor output limit and throttle boost](#motor-output-limit-and-throttle-boost)
16. [How the mixer handles a motor at its limit](#how-the-mixer-handles-a-motor-at-its-limit)

## One-line glosses

Use one of these the first time a setting is named to the pilot, in a card, a revert block or a list of alternatives.

| Setting | Say |
|---------|-----|
| P | how hard the quad pushes back when it is not turning at the rate the sticks ask for |
| I | what holds the quad's attitude against a steady push such as wind |
| D | the damping, like a shock absorber: it resists sudden changes in rotation |
| D max (`d_max_*`, `d_max_gain`, `d_max_advance`) | lets D rise for a moment when the quad or the sticks move sharply |
| TPA (`tpa_rate`, `tpa_breakpoint`) | turns D down as throttle goes up |
| D-term lowpass (`dterm_lpf*`) | filters vibration out of D before it reaches the motors; more filtering is cooler but makes D act later |
| Gyro lowpass (`gyro_lpf*`) | filters vibration out of the gyro signal that everything else uses |
| RPM filter | removes each motor's own vibration, using the speed the ESC reports |
| Dynamic notch | finds the strongest remaining vibration, usually the frame, and removes it |
| Dynamic idle (`dyn_idle_min_rpm`) | keeps the slowest motor above a set speed, in place of a fixed minimum motor command |
| `motor_idle` | the fixed minimum motor command when dynamic idle is off |
| Feedforward (`f_*`) | pushes the motors as soon as the stick moves, before any error builds up |
| RC smoothing (`rc_smoothing_auto_factor`) | smooths the stepped stick signal from the radio; more smoothing is calmer and slower |
| I-term relax (`iterm_relax_cutoff`) | stops I building up during a flip, which would bounce the quad back at the end |
| Anti-gravity (`anti_gravity_gain`) | holds the nose steady while throttle changes quickly |
| Sag compensation (`vbat_sag_compensation`) | holds power back on a full pack so the quad feels the same as the pack empties |
| Thrust linearisation (`thrust_linear`) | strengthens corrections at low throttle and softens them at high throttle |
| `motor_output_limit` | caps the top of the motor range |
| PID profile | a saved set of tune settings; the quad has several and a switch or the OSD picks one |

## P, I and D

| Setting | Default (2026.6) | Range |
|---------|------------------|-------|
| `p_roll`, `i_roll`, `d_roll` | 45, 80, 30 | 0 to 250 |
| `p_pitch`, `i_pitch`, `d_pitch` | 47, 84, 34 | 0 to 250 |
| `p_yaw`, `i_yaw`, `d_yaw` | 45, 80, 0 | 0 to 250 |

- **What they are.** The three parts of the correction the flight controller applies on each axis. P pushes back in proportion to how far the rotation rate is from what the sticks ask for. I adds up error that persists, so the quad holds its attitude against a steady push such as wind or an off-centre battery. D pushes against how fast the rotation rate is changing, which damps the motion the way a shock absorber does.
- **Mechanism.** D is computed from the gyro after the D-term filters, so it reacts to the quad's movement and not to the sticks. It is then scaled by D max and by TPA.
- **Raise P.** Stronger, quicker correction and tighter stick tracking. Too much and the quad overshoots and oscillates quickly, worst in hard turns. P needs D to stay damped: raising P without D lowers the stability margin.
- **Raise D.** More damping: less overshoot, less bounce, steadier recovery from a disturbance such as propwash. The cost is noise. D amplifies gyro noise in proportion to frequency, so more D means more high-frequency chatter sent to the motors: heat, current, and in the worst case a motor burnt on the bench. More D is only available if the log shows noise headroom.
- **Raise I.** Holds attitude more firmly through throttle changes and wind. Too much gives a slow bounce back after a flip or roll stops.
- **Expected feel.** Betaflight's guide method is to fix D, then raise P until just before the quad bounces back at the end of a sharp move. Its numbers are for 5 inch quads and do not transfer.
- **Seen in a log as.** `flight_review` loop table: controller gain and phase lead by frequency, crossover and phase margin estimates. D level and motor dither columns show the noise cost. The what-if rows (`--whatif p=1.15`, `--whatif d=1.25`) estimate the effect before flying.
- **Working step.** 10 to 25 percent at a time, one axis family at a time (roll and pitch together unless the log shows they differ).
- **Check the firmware first.** On 4.2 to 4.5 the base D is `d_min_roll` and `d_roll` is the peak. On 2025.12 and later `d_roll` is the base and `d_max_roll` is the peak. Never write a D value before confirming which naming the board uses.

## D max (dynamic D)

| Setting | Default (2026.6) | Range | Note |
|---------|------------------|-------|------|
| `d_max_roll`, `d_max_pitch`, `d_max_yaw` | 40, 46, 0 | 0 to 250 | Peak D |
| `d_max_gain` | 0 (37 on 2025.12) | 0 to 100 | How readily quad movement raises D |
| `d_max_advance` | 35 (20 on 2025.12) | 0 to 200 | How readily stick movement raises D |

- **What it is.** A way to fly with a low D most of the time (quiet, cool motors) and a higher D only in the moments that need damping.
- **Mechanism.** If `d_max` is above `d` on an axis, D is multiplied by a factor between 1 and `d_max / d`. The factor rises with the larger of two signals: how fast the gyro is accelerating (scaled by `d_max_gain`) and how fast the setpoint is moving (scaled by `d_max_advance`). The factor is smoothed at 35 Hz. TPA is applied afterwards.
- **What the defaults mean on 2026.6.** With `d_max_gain = 0`, only stick movement raises D. A disturbance with the sticks still, propwash for example, gets base D and nothing more. On 2025.12 the default of 37 lets quad movement raise D as well.
- **Raise `d_max`.** Higher ceiling, no change at rest. **Raise `d_max_gain`.** D reaches the ceiling on smaller disturbances, which should damp a knock or propwash harder; on a noisy quad, noise alone can hold D raised. **Raise `d_max_advance`.** D reaches the ceiling on gentler stick movements. These follow from the mechanism; no source measures the effect, so present them as predictions.
- **Turn it off.** Set `d_max_*` equal to `d_*`. D is then constant, which makes tuning easier to reason about. A `d_max` set below `d` is reset to 0 when the config is validated.
- **Cost.** Any boost adds D noise while it is active.
- **Seen in a log as.** `debug_mode = D_MAX` logs the two signals, the effective D and the multiplier for one axis.
- **Caution.** The simplified tuning sliders overwrite `d_max`.

## TPA

| Setting | Default | Range |
|---------|---------|-------|
| `tpa_mode` | D | PD, D |
| `tpa_rate` | 65 | 0 to 100 (percent) |
| `tpa_breakpoint` | 1350 | 1000 to 2000 (1350 is 35% throttle) |
| `tpa_low_rate`, `tpa_low_breakpoint`, `tpa_low_always` | 20, 1050, OFF | |

- **What it is.** Throttle PID attenuation. It turns D down (and P as well in PD mode) as throttle rises, because motors and props respond more strongly at high RPM and noise rises with RPM.
- **Mechanism.** Below the breakpoint the factor is 1. Above it the factor falls in a straight line to `1 - tpa_rate / 100` at full throttle. At defaults D is untouched up to 35% throttle, is 60% of its value at 75% throttle and 35% at full throttle. I and feedforward are never scaled. The low-throttle cut (`tpa_low_*`) applies only until throttle first passes the low breakpoint after power-up, unless `tpa_low_always` is ON.
- **Lower `tpa_rate`.** More D kept at high throttle, so more damping there. If lack of damping is why the quad shakes at speed, it should be steadier in fast, high-throttle flight; that is a prediction to check, not a known result. Cost: more D noise and motor heat at high throttle, and it may feel sharper there. **Raise `tpa_breakpoint`.** The cut starts later and is steeper.
- **What it does not do.** `tpa_rate` and `tpa_breakpoint` change nothing below the breakpoint. Check where the pilot hovers before saying hover is unaffected: a heavy quad can hover above 35% throttle. Separately, `tpa_low_*` cuts D below 5% throttle, by default only until throttle is first raised after arming.
- **Seen in a log as.** Stick-still wobble that grows with throttle; in the loop table, the "D kept" column and falling phase margin at 75% and full throttle. `--whatif tpa_rate=35` shows the estimate and the D-noise cost.
- **Working step.** 15 to 30 points of `tpa_rate`.
- **Not for quads.** `tpa_mode = PDS`, `tpa_curve_*` and `tpa_speed_*` are wing features.

## D-term lowpass filters

| Setting | Default | Range |
|---------|---------|-------|
| `dterm_lpf1_dyn_min_hz`, `dterm_lpf1_dyn_max_hz` | 75, 150 | 0 to 1000 (0 turns the dynamic filter off) |
| `dterm_lpf1_static_hz` | 75 | 0 to 1000 (ignored while the dynamic filter is on) |
| `dterm_lpf2_static_hz` | 150 | 0 to 1000 (0 is off) |
| `dterm_lpf1_type`, `dterm_lpf2_type` | PT1 | PT1, BIQUAD, PT2, PT3 |
| `simplified_dterm_filter_multiplier` | 100 | 10 to 200 (percent of the defaults) |

- **What they are.** Two lowpass filters that remove high-frequency noise from the signal D is computed from. D multiplies noise by frequency, so without them D sends motor and frame vibration straight to the motors.
- **Mechanism.** Filter 1 moves with throttle between its min and max cutoff (higher throttle, higher cutoff). Filter 2 is fixed. A cutoff of 0 turns that filter off.
- **Raise the cutoffs (less filtering).** D acts with less delay, so it should damp better at the frequencies where the quad wobbles (a prediction: check it in the next log). Cost: more noise to the motors. **Lower them (more filtering).** Cooler, quieter motors, but D arrives later. As a guide for your own reasoning, a single PT1 delays a 30 Hz wobble by 11 degrees of phase at a 150 Hz cutoff and by 22 degrees at 75 Hz; two filters add up. To the pilot say "D acts later", not degrees.
- **Hard rule.** Never propose lighter D-term filtering than the firmware default unless the log shows noise headroom (low motor dither, low D level), and say how far the proposal departs from the default. Betaflight's own autotune is barred from recommending less D-term filtering, because too little can overheat motors or cause a flyaway. If the pilot already runs lighter filtering than default, treat it as their choice, say what it costs, and ask before changing it.
- **Seen in a log as.** "Motor dither above 150 Hz" and "D roll / D pitch" level in `flight_review`; the D-term spectrum from `spectral_analysis --signal dterm`. `--whatif dterm_lpf=150:300` estimates the phase cost and the noise saved.
- **Caution.** With `simplified_dterm_filter = ON`, applying the sliders rewrites the cutoffs to the defaults times the multiplier.

## Gyro lowpass filters

| Setting | Default | Range |
|---------|---------|-------|
| `gyro_lpf1_dyn_min_hz`, `gyro_lpf1_dyn_max_hz` | 250, 500 | 0 to 1000 |
| `gyro_lpf1_static_hz` | 250 | 0 to 1000 |
| `gyro_lpf2_static_hz` | 500 | 0 to 1000 |

- **What they are.** Lowpass filters on the gyro signal that feeds P, I and D alike.
- **Mechanism.** Filter 2 runs on every gyro sample before the signal is handed to the PID loop; if it is off, the samples are simply averaged. Then, once per PID loop: RPM filter, static notches, filter 1, dynamic notch.
- **Raise or remove.** Less delay on everything, which should help the quad resist disturbances. Cost: more noise through P and D. With a working RPM filter many quads fly with these reduced or off; that is a deliberate trade and needs the noise evidence to support it.
- **Seen in a log as.** Gyro spectrum from `spectral_analysis`; motor dither in `flight_review`.

## RPM filter and dynamic notch

| Setting | Default | Range |
|---------|---------|-------|
| `rpm_filter_harmonics` | 3 | 0 to 3 (0 is off) |
| `rpm_filter_q` | 500 | 250 to 3000 |
| `rpm_filter_min_hz`, `rpm_filter_fade_range_hz` | 100, 50 | 30 to 200, 0 to 1000 |
| `motor_poles` | 14 | 4 to 255 |
| `dyn_notch_count`, `dyn_notch_q` | 3, 300 | 0 to 7, 1 to 1000 |
| `dyn_notch_min_hz`, `dyn_notch_max_hz` | 100, 600 | 20 to 250, 200 to 1000 |

- **What they are.** Narrow notch filters. The RPM filter places notches exactly on each motor's rotation frequency and its harmonics, using RPM telemetry from the ESCs. The dynamic notch finds the largest remaining peaks, usually frame resonances, and notches those.
- **Mechanism.** The RPM filter needs bidirectional DShot. Each notch sits at harmonic times motor frequency, where motor frequency is computed from eRPM and `motor_poles`. With defaults a notch is at full depth above 150 Hz, fades out towards 100 Hz and is off below it. The dynamic notch is disabled if the PID loop runs below 2 kHz.
- **Wrong `motor_poles`.** Every notch lands at the wrong frequency by the ratio of true to configured poles. Configuring 14 on a 12-pole motor puts all notches 14% too low, where they add delay and remove nothing. Count the magnets or check in a log that the notches sit on the motor lines.
- **Fewer or narrower notches.** Less delay, more motor noise let through.
- **Seen in a log as.** Motor lines in the gyro spectrum (`spectral_analysis`): a filtered line should be far below the unfiltered one.

## Dynamic idle and motor idle

| Setting | Default | Range | Unit |
|---------|---------|-------|------|
| `dyn_idle_min_rpm` | 0 (off) | 0 to 200 | hundreds of RPM (30 is 3000 RPM) |
| `dyn_idle_p_gain`, `dyn_idle_i_gain`, `dyn_idle_d_gain` | 50 | | |
| `dyn_idle_max_increase` | 150 | 10 to 255 | tenths of a percent of motor range |
| `motor_idle` | 550 | 0 to 2000 | hundredths of a percent (550 is 5.5%) |

- **What it is.** With dynamic idle off, no motor is ever commanded below a fixed floor (`motor_idle`). With it on, the fixed floor is removed and the firmware instead holds the slowest motor at or above a target RPM, raising the floor only when a motor is about to turn too slowly.
- **Mechanism.** Needs bidirectional DShot. A small controller watches the slowest motor's RPM and raises the floor for all motors when it falls below `dyn_idle_min_rpm`. When RPM is above target the floor can fall to zero drive (the source says this is to allow zero motor drive), so a motor can be slowed harder than a fixed idle permits. Before throttle is first raised past `airmode_start_throttle_percent`, the added floor is capped at the `motor_idle` value.
- **Raise `dyn_idle_min_rpm`.** Motors are kept spinning faster at zero throttle. Betaflight's guide reports quicker spool-up and better stability at zero throttle, at the cost of weaker braking, a floatier feel and less hang time when inverted. **Lower it.** The reverse, with more risk of a motor stalling or desyncing at zero throttle.
- **Numbers.** The only official figure is 30 to 40 for a 5 inch quad. Smaller props are commonly run at a higher value, but no sourced figure exists for them. Step by 5 to 10 and judge by the log and the feel.
- **Seen in a log as.** In `flight_review`: the slowest motor's speed below 15% throttle, the share of time a motor sits at the floor there, wobble in the 0 to 15% band, and the wobble after throttle-up figure.
- **Changing it changes two things.** Turning it on also removes the fixed idle floor. In the air that means a motor may be slowed to a stop for a moment when the quad needs to brake hard on that corner, where before it was always kept turning at the `motor_idle` command. Tell the pilot both halves, and compare against a baseline flown the same way.

## Feedforward

| Setting | Default | Range |
|---------|---------|-------|
| `f_roll`, `f_pitch`, `f_yaw` | 120, 125, 120 | 0 to 1000 |
| `feedforward_jitter_factor` | 7 | 0 to 20 |
| `feedforward_smooth_factor` | 65 | 0 to 95 |
| `feedforward_averaging` | 2_POINT | OFF, 2_POINT, 3_POINT, 4_POINT |
| `feedforward_boost` | 15 | 0 to 50 |
| `feedforward_transition` | 0 | 0 to 100 |
| `feedforward_max_rate_limit` | 90 | 0 to 200 |

- **What it is.** A push to the motors in proportion to how fast the stick is moving, applied before any error has built up. It makes the quad start and stop turning with the stick, not after it.
- **Mechanism.** On each radio packet the firmware takes the change in setpoint times the packet rate, smooths it (`feedforward_smooth_factor`), adds a boost for stick acceleration (roll and pitch only), scales the result down for very small stick steps (`feedforward_jitter_factor`), averages over the last packets (`feedforward_averaging`), then multiplies by the F gain. It shares the RC smoothing filter with the setpoint.
- **Raise F.** Less lag between stick and quad, sharper starts. Cost: anything in the stick signal that is not intended movement, link noise and thumb shake, is pushed to the motors too. Betaflight's guide says raising feedforward, like lowering RC smoothing, can make a quad feel twitchier; treat that as a risk to watch for, not a certainty. **Lower F.** Smoother, with more lag.
- **Raise `feedforward_jitter_factor`.** Small, slow stick movements produce less feedforward, so hover and slow cruising are smoother while fast moves keep full feedforward. **Raise `feedforward_smooth_factor`.** Smoother, with a little more delay.
- **Test.** To find out whether twitches come from feedforward, fly once with F at zero. If they vanish, they came through the stick path.
- **Seen in a log as.** Tracking lag in milliseconds in `flight_review`; the F term trace while the sticks are held still.
- **Pilot choice.** Feedforward is a matter of taste. If the pilot has set it away from default, or says they do not want it changed, leave it alone.

## RC smoothing

| Setting | Default | Range |
|---------|---------|-------|
| `rc_smoothing` | ON | OFF, ON |
| `rc_smoothing_auto_factor` | 30 | 0 to 250 |
| `rc_smoothing_auto_factor_throttle` | 30 | 0 to 250 |
| `rc_smoothing_setpoint_cutoff`, `rc_smoothing_throttle_cutoff` | 0 (auto) | 0 to 255 Hz |

- **What it is.** A filter that turns the stepped stick signal from the radio link into a smooth curve.
- **Mechanism.** A third-order lowpass on setpoint, throttle and feedforward. In auto mode its cutoff is `link rate x 1.5 / (1 + auto_factor / 10)`, never below 15 Hz.

  | Auto factor | 150 Hz link | 250 Hz link | 500 Hz link |
  |-------------|-------------|-------------|-------------|
  | 30 (default) | 56 Hz | 93 Hz | 187 Hz |
  | 60 | 32 Hz | 53 Hz | 107 Hz |
  | 90 | 22 Hz | 37 Hz | 75 Hz |

  The firmware drops the fraction, so the table does too.

- **Raise the factor.** Lower cutoff: smoother setpoint and feedforward, more delay between stick and quad. Betaflight's guide suggests 90 and above to suppress noise from the stick gimbals, at the price of stick delay. It hides uneven packet timing from the link; it does not repair it. **Lower it.** Sharper stick feel; more link noise and thumb shake reach the motors, which can read as twitchiness.
- **Seen in a log as.** The header field `rc_smoothing_active_cutoffs_ff_sp_thr` gives the cutoffs actually in use, and `rc_smoothing_rx_smoothed` the measured link rate.

## I-term relax and I-term windup

| Setting | Default | Range |
|---------|---------|-------|
| `iterm_relax` | RP | OFF, RP, RPY, RP_INC, RPY_INC |
| `iterm_relax_type` | SETPOINT | GYRO, SETPOINT |
| `iterm_relax_cutoff` | 15 | 1 to 50 Hz |
| `iterm_windup` | 80 | 20 to 100 (percent of `pidsum_limit`) |

- **What it is.** I-term relax stops I from building up during fast stick movements. Without it, I collects the tracking error of a flip and releases it as a bounce back when the flip stops.
- **Mechanism.** The setpoint is high-pass filtered at `iterm_relax_cutoff`. The faster the setpoint is changing, the less error is fed to I; above 40 deg/s of high-passed setpoint, I is frozen.
- **Lower the cutoff.** I is suppressed for longer around each move: less bounce back, slightly weaker attitude hold during the move. Larger, slower quads use lower values. **Raise it.** I recovers sooner.
- **`iterm_windup`.** A cap on how large I can grow, as a share of the PID sum limit.
- **Seen in a log as.** The I trace swelling during a flip and a slow overshoot after it.

## Anti-gravity

| Setting | Default | Range |
|---------|---------|-------|
| `anti_gravity_gain` | 80 | 0 to 250 |
| `anti_gravity_cutoff_hz` | 5 | 2 to 50 |
| `anti_gravity_p_gain` | 100 | 0 to 250 |

- **What it is.** A brief boost to I and P on roll and pitch while throttle is changing quickly, so the nose does not dip or rise during a punch or chop.
- **Mechanism.** The boost follows the rate of change of throttle, weighted towards low throttle. It adds to the I gain and multiplies P while it lasts. Gain 0 turns it off. Yaw is not boosted.
- **Raise the gain.** Attitude holds better through throttle punches and chops. Too high and the quad can wobble during the throttle change.
- **Seen in a log as.** Pitch or roll error during fast throttle changes with the sticks still.

## Battery sag compensation

| Setting | Default | Range |
|---------|---------|-------|
| `vbat_sag_compensation` | 0 | 0 to 150 (percent) |
| `vbat_sag_lpf_period` | 2 | 1 to 255 (tenths of a second) |

- **What it is.** Makes the quad respond the same on a full pack as on a nearly empty one.
- **Mechanism.** It does not add power to a tired pack. It holds power back on a fresh one: the top of the motor range is lowered while the cells are full and restored as voltage falls towards the warning voltage. At 100 with a 3.5 V warning voltage the range loses about 17% at 4.2 V per cell, tapering to nothing at 3.5 V. At 70 it loses about 12%. It needs the flight controller's own voltage reading; with the ESC as voltage source nothing is cut.
- **Raise it.** More even throttle and PID feel through the pack, so one tune fits the whole flight. Cost: less punch on a full pack, and the pilot loses the feeling of the pack sagging as a cue to land. Watch the voltage readout.
- **Seen in a log as.** Wobble and tracking compared between the start and the end of a pack.

## Thrust linearisation

| Setting | Default | Range |
|---------|---------|-------|
| `thrust_linear` | 0 | 0 to 150 (percent) |

- **What it is.** Props make little thrust change per step at low RPM and a lot at high RPM. This setting bends the motor command so a given correction has a more even effect across the range.
- **Mechanism.** With `e = thrust_linear / 100`, a correction is multiplied by about `1 + e + e^2` when a motor is near idle and by `1 - e + e^2` near full output. At 20 that is 1.24 times the authority at the bottom and 0.84 at the top. Throttle is pre-reduced so the hover point stays about where it was.
- **Raise it.** Stronger corrections at low throttle, where small quads are weakest, and gentler ones at high throttle. Cost: more motor noise and heat at low throttle, since noise is amplified with everything else.
- **Seen in a log as.** Low-throttle wobble and propwash moments compared with high-throttle wobble.

## Motor output limit and throttle boost

| Setting | Default | Range |
|---------|---------|-------|
| `motor_output_limit` | 100 | 1 to 100 (percent) |
| `throttle_boost` | 5 | 0 to 100 |
| `throttle_boost_cutoff` | 15 | 5 to 50 Hz |

- **`motor_output_limit`.** Lowers the top of the motor range, usually to protect motors on a higher cell count. Throttle and PID corrections are both rescaled into the smaller range, so at 90 every correction is about 10% weaker than at 100. A tune made at one limit is slightly soft or sharp at another.
- **`throttle_boost`.** Adds a short kick to throttle when the throttle stick moves quickly, in both directions, to hide motor lag. More boost, snappier throttle; it does not affect roll, pitch or yaw.

## How the mixer handles a motor at its limit

Read this before calling anything "motor saturation".

- With the default mixer, when the fastest motor would pass the top of its range, the firmware lowers throttle for all motors so the difference between them is kept. The quad loses thrust, not control. A motor at its cap during full-throttle flight is expected.
- In the same way, when the slowest motor would fall below the floor, throttle is raised so the difference is kept. With airmode on this holds at any throttle. With airmode off the corrections are also scaled down below half throttle, so the quad has less control near zero throttle.
- Each axis is limited to `pidsum_limit` (`pidsum_limit_yaw` on yaw) before mixing. A correction larger than that is cut there, whatever the motors are doing.
- Beyond that, control is lost only when the spread between the fastest and slowest motor is larger than the whole motor range. The corrections are then shrunk on all axes together. `flight_review` counts the samples with one motor at the cap while another is at the floor ("cap and floor at once"). Noise in the motor commands produces the same picture, so read it beside motor dither for the same throttle band: high dither means noise, low dither means the quad ran out of range. If the figure is near zero, the quad is not running out of authority and gains are still the right place to look.
