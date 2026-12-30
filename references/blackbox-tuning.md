# Tuning from ordinary blackbox logs

Use this when a pilot wants a quad to fly better and shares one or more ordinary flight logs (freestyle, cruising, racing; no chirp needed). It covers how to find evidence in the log, how to choose one change, how to explain it so the pilot can decide, and how to judge the next flight.

The pilot decides. Your job is to give them what they need to decide well: what the setting is, what it does, why this quad needs it, what they should feel, what it costs and how to undo it. A list of `set` lines without that is not a recommendation.

## Contents

1. [Rules](#rules)
2. [Session loop](#session-loop)
3. [Step 1: context](#step-1-context)
4. [Step 2: evidence](#step-2-evidence)
5. [Step 3: from evidence to candidates](#step-3-from-evidence-to-candidates)
6. [Step 4: choose one change](#step-4-choose-one-change)
7. [Step 5: the recommendation card](#step-5-the-recommendation-card)
8. [Step 6: flight brief](#step-6-flight-brief)
9. [Getting the logs off the quad](#getting-the-logs-off-the-quad)
10. [Step 7: judge the result](#step-7-judge-the-result)
11. [When to suggest a chirp flight](#when-to-suggest-a-chirp-flight)
12. [Reading flight_review](#reading-flight_review)
13. [Mistakes this method exists to prevent](#mistakes-this-method-exists-to-prevent)

## Rules

1. **One change per flight.** A change is one setting, or one family that only makes sense together (roll and pitch D, for example). If two things change and the flight is better or worse, nobody knows which did it. This is the skill's own working rule; hold to it even when several fixes look obvious.
2. **Every change gets a card** (step 5). No card, no change.
3. **Say how sure you are.** Mark each claim as measured in this log, estimated from this log, read from firmware source, or a general rule. Never present an estimate as a measurement.
4. **Predict before the flight, check after.** State which number in the next log should move, in which direction and by roughly how much, and what the pilot should feel. Decide the keep or revert rule before the flight.
5. **The pilot's report outranks the numbers.** If they say it flies worse, revert first, then find out why. Do not argue from a metric.
6. **Settings the pilot chose are theirs.** A value away from the firmware default is deliberate until the pilot says otherwise. Ask before changing it, and never slip it into another change. If the pilot rules a setting out ("no feedforward"), it stays out for the session.
7. **Read the firmware version before touching D.** On 4.2 to 4.5 base D is `d_min_*` and `d_*` is the peak; on 2025.12 and later base D is `d_*` and the peak is `d_max_*`.
8. **Read the live value and default** with `get <name>` (current value, allowed range, default) before proposing a number. Defaults move between releases.
9. **Never loosen D-term filtering below the firmware default without measured noise headroom**, and never recommend a value outside the safe ranges in `parameters.md` without flagging it.
10. **Always have a next step.** After every verdict, name the next candidate and why. If the evidence is thin, say what flight would make it better. "Nothing more to try" is not an acceptable answer while the pilot's complaint stands; "the remaining cause is mechanical or a limit of the airframe, and here is how to confirm it" is.
11. **Saving reboots the flight controller.** Show the change, get a yes, then save.
12. **A revert is a flight too.** When you put a setting back, say what should return, which figure in the next log shows it, and what comes after.
13. **One route for the next flight.** Recommend one change and one flight. Mention the alternatives in a line each, then give the order: "if this works the next is X, if not Y". Put any questions together at the end.
14. **Gloss every setting you name**, the first time you name it, in one plain line. That includes settings in a revert block and in the list of alternatives. `tuning-explainers.md` has a gloss for each.
15. **Speak in what the pilot can check.** No decibels and no "phase lead" in what the pilot reads: give a ratio ("2.5 times as much") or say what happens ("D acts later"). The figure in "How we will check" must be one that `flight_review` prints, quoted with today's value, and never a single worst moment.
16. **Keep it short.** About five lines of evidence before the card, about 600 words in all, card lines under 80 columns. Detail goes in a follow-up when the pilot asks.

## Session loop

```
context -> baseline log -> evidence -> candidates -> ONE change with a card
        -> pilot agrees -> apply -> flight brief -> fly -> compare -> keep / revert / step further
        -> next candidate
```

Keep a short running record in the conversation: the pilot's goal in their words, settings ruled out, the baseline log, and a table of changes tried with the verdict on each. Repeat the table whenever a new log arrives so the pilot can see where the session stands. The rows below are made up to show the layout.

| Flight | Change | Predicted | Measured | Pilot said | Verdict |
|--------|--------|-----------|----------|------------|---------|
| 1 | baseline | | roll wobble 11.8 deg/s above 75% throttle | "wobbles in fast turns" | |
| 2 | `tpa_rate` 65 to 35 | wobble above 75% down a quarter or more | 8.1 deg/s | "steadier at speed" | kept |

## Step 1: context

Establish, from the log header, the live flight controller or the pilot:

- Firmware version (decides setting names and defaults).
- The quad: prop size, cells, weight class, what it carries. Published numbers are for 5 inch quads; say so when the quad is smaller or larger.
- The goal in the pilot's words, and what each word means in the air. "Propwash" is a shake when the quad descends into its own disturbed air and throttle comes back up. "Snappy" may mean less delay between stick and quad, a faster stop at the end of a move, or more rotation for the same stick movement (which is rates, not tune). Ask which, once, if it is not clear.
- Anything they do not want changed.
- Which settings differ from default (`flight_review` prints "Tune as logged" with the default beside each value that differs). These are the pilot's choices: note them, do not fix them.
- Mechanical state if there is any doubt: props, motor screws, a loose camera or battery. No setting fixes a bent prop.

## Step 2: evidence

Run the review. It needs no special flight.

```
python -m scripts.flight_review <log.bbl>
python -m scripts.flight_review <new.bbl> --compare <old.bbl>
python -m scripts.flight_review <log.bbl> --whatif tpa_rate=35 --whatif d=1.25
python -m scripts.flight_review <log.bbl> --event 99.3 --axis roll
```

If the pilot landed with logging still on, the review finds the landed tail and leaves it out, saying so under the file name: touchdown bumps (accelerometer jolts at low throttle just before the quad comes to rest), or the quad sitting armed on the ground (idle throttle, accelerometer steady at one g, gyro still). It cuts 0.5 s before the first bump or before the rest. Tell the pilot when it did, since ground time would otherwise count as calm low-throttle flight and the bumps as wobble. `--no-trim` keeps the tail. Without accelerometer logging it cannot check.

`--event` prints setpoint, gyro, the P, I, D and F terms, each motor and the slowest motor's speed every 10 ms around one moment (time as in the worst moments table; `--span` sets the half-width, default 0.4 s). Use it on the twitches the pilot reports before naming a cause: it shows whether a kick is a ring at the loop's own frequency, a motor slowed almost to a stop, or a stick move.

Add `python -m scripts.spectral_analysis <log.bbl>` when noise is the question and `python -m scripts.step_response <log.bbl> --bandpass --active-only` when the complaint is overshoot or bounce at the end of stick moves (indicative on an ordinary log: it needs sharp stick moves to work from). See [Reading flight_review](#reading-flight_review) for what each section means and how far to trust it.

Quote the numbers to the pilot in plain terms. "At 75 to 100% throttle the quad shakes 2.6 times as much as at half throttle with the sticks still" is evidence. "The log shows some wobble" is not.

## Step 3: from evidence to candidates

Match what the log shows to a mechanism, then list every setting that acts on that mechanism. Use `tuning-explainers.md` for what each one does. Mechanical causes come first whenever a symptom is new or sudden.

| The log shows | Likely mechanism | Candidates, mildest first | Does not help |
|---------------|------------------|---------------------------|---------------|
| Wobble after throttle-up is 1.5 times ordinary flight or more (propwash with the sticks still) | Too little damping where the loop is weakest, at low motor speed | More base D if noise allows; `d_max_gain` above 0 so disturbances raise D (2026.6 default is 0); `dyn_idle_min_rpm` to keep motors turning faster; `thrust_linear` for stronger corrections at low throttle | TPA (acts only above its breakpoint) |
| Pilot reports propwash but wobble after throttle-up is no higher than ordinary flight | The shake comes with stick movement (the end of a flip or a turn), which the stick-still figures leave out on purpose | Ask for the flight in step 6 (dives, then throttle-up with hands off roll and pitch); run `step_response` for the end of stick moves; then the candidates in the row above | Guessing from single worst moments |
| Stick-still wobble grows with throttle and "D kept" falls to a small share at high throttle | TPA may be removing the damping at high throttle (frame vibration also rises with throttle, so check for a distinct peak) | Lower `tpa_rate`; raise `tpa_breakpoint` | Dynamic idle, anti-gravity |
| Motor dither above 150 Hz is high (about 4% of range or more), or motors come down hot | D-term and gyro noise reaching the motors | Restore D-term lowpass towards the default; lower D; check props and motor bearings | More D |
| Motor dither is low (under about 1.5%) and the quad still wobbles | There is noise headroom | Raise D 15 to 25%; then consider a higher D-term cutoff | |
| Long tracking lag, pilot wants a quicker response | Stick path is slow | Lower `rc_smoothing_auto_factor`; raise F; raise P with D | Dynamic idle |
| Twitches while the sticks are nearly still, F term active | Link noise or thumb shake through feedforward | Raise `feedforward_jitter_factor`; raise `rc_smoothing_auto_factor`; lower F. Test: one flight with F at zero | P and D changes |
| A distinct peak at one frequency in every throttle band | Frame or mount resonance | Find the loose part; dynamic notch settings | PID changes |
| A peak that moves with throttle | Motor noise getting past the RPM filter | Check `motor_poles`, bidirectional DShot, RPM filter harmonics | Lowpass changes |
| "Cap and floor at once" well above zero, motor dither high in the same band | Noise in the motor commands is filling the motor range | D-term lowpass towards the default; lower D | More D |
| "Cap and floor at once" well above zero, motor dither low | The quad runs out of motor range | Weight, props, battery, rates; `motor_output_limit` if it is below 100 | Any gain |
| A motor at its cap at high throttle, never cap and floor at once | Normal: the mixer trades thrust to keep control | Nothing to fix | |
| Bounce back at the end of flips and rolls | I released after the move, or too little D | Lower `iterm_relax_cutoff`; raise D | TPA |
| Nose dips or rises on a throttle punch, sticks still | Attitude not held through throttle changes | Raise `anti_gravity_gain` | |
| Feel changes through the pack; voltage sags below about 3.3 V per cell | Battery | `vbat_sag_compensation`; a healthier pack | |

If nothing in the table fits, say so, describe what the log does show, and ask for a flight that contains the problem (step 6).

## Step 4: choose one change

Rank the candidates and pick one:

1. Does it act where the problem is? (Throttle range, frequency, stick-still or stick-moving.) Discard any that cannot.
2. How strong is the evidence for it in this log?
3. What does it cost, and does the log show room for that cost? More D needs noise headroom. Lighter filtering needs low dither.
4. Is it reversible in one line, and is the step large enough to feel but small enough to be safe? Use the working steps in `tuning-explainers.md`.
5. Does it touch something the pilot ruled out or set on purpose? Then it is not a candidate until they say so.

Run `--whatif` for the front runners when the review supports it (P, I, D, TPA and D-term lowpass). Use the result to rank candidates against each other, not as a promise. The predictions have missed: on a 2.5 inch quad, D +20% was predicted to cut the roll disturbance peak at 75% throttle from x2.15 to x1.78, and the next flight showed no change in measured wobble. Say so when a what-if is part of the case. Skip the what-if rows when the review marks the loop estimate NOT TRUSTWORTHY.

Present the choice and, in a line or two each, the candidates you did not pick and why. The pilot may prefer one of those, and seeing them shows what comes next.

## Step 5: the recommendation card

Use this for every proposed change. Keep each part to a sentence or two of plain language; no unexplained abbreviations.

```
Change: <setting> from <current> to <proposed>   (firmware default <d>, allowed <range>)

What it is:          what the setting controls, in plain words.
What it does now:    its effect on this quad at the current value, with a number.
Why I suggest it:    the evidence from this log, with numbers, and the mechanism that links them.
What you should feel: what changes in the air, and in which part of the flight.
What will not change: the parts of the complaint this does not address.
Cost and risk:       what gets worse, and what to watch for after the flight (motor heat, twitchiness).
How sure I am:       measured / estimated from this log / firmware source / general rule, and what would prove it wrong.
How we will check:   which figure in the next log should move, by about how much, and the keep or revert rule.
To undo:             set <setting> = <current>
```

Then the CLI block, ending with `save`, and a request for a yes before applying.

Worked example (a 2.5 inch quad on 2S, firmware 2026.6):

```
Change: tpa_rate from 65 to 35   (firmware default 65, allowed 0 to 100)

What it is:          TPA turns the D gain down as throttle goes up. D is the part of the controller
                     that damps wobble, like a shock absorber. tpa_rate is how much is removed at
                     full throttle.
What it does now:    Nothing between 5% and 35% throttle. From 35% up D falls steadily: at 75%
                     throttle you have 60% of it left and at full throttle 35%.
Why I suggest it:    With the sticks still, roll shakes 2.3 deg/s at low throttle and 11.8 deg/s
                     above 75% throttle, five times as much (measured, the top figure from 2.8 s
                     of flight). The damping is being removed where the quad shakes most.
What you should feel: If the cause is right, steadier in fast forward flight and hard,
                     high-throttle turns.
What will not change: Anything below 35% throttle: hover, slow flight, the catch after a dive.
Cost and risk:       More D at high throttle means more noise to the motors there, about 1.9 times
                     at full throttle (estimate). It may also feel sharper at speed. Feel the
                     motors after the first flight; if they are too hot to hold, undo it.
How sure I am:       The wobble figures are measured. That TPA is the cause is an inference: the
                     loop estimate agrees (it puts the quad much closer to oscillation at full
                     throttle than in hover) but that estimate is not validated on ordinary logs,
                     and frame vibration also rises with throttle. No published source says what
                     35 feels like on a quad this size.
How we will check:   "Stick-still wobble", 75-100% row, roll: 11.8 deg/s today. A quarter lower
                     with cool motors and we keep it. No change and we put it back.
To undo:             set tpa_rate = 65
```

After the card, one line on each alternative and the order, for example: "If this works, the next step is the D-term lowpass (it filters noise out of D before it reaches the motors), because the extra D will carry more noise. If it does not, the next is `d_max_gain`."

## Step 6: flight brief

Tell the pilot what to fly so the next log can answer the question. Two logs can only be compared if the flights are alike.

- Same props, same kind of pack at a similar charge, similar wind. Note anything that differs.
- Fly the usual way, and include the manoeuvre that shows the problem several times: for propwash, four or more straight dives with the throttle cut and then brought back up firmly, hands off roll and pitch (the throttle-up figure only counts those with the sticks still); for high-throttle wobble, a few full-throttle straights of two seconds or more with the sticks still.
- Add ten seconds of hover and a few sharp stick snaps on roll and on pitch. These feed the loop estimate.
- Keep the blackbox rate at 1 kHz or higher so motor noise above 150 Hz is visible. Erase the flash first if space is short.
- Ask for one sentence on how it felt, before they look at any numbers.

To try two variants on the same day, copy PID profile 1 to profile 2 (Configurator PID tab, or the MCP `copy_pid_profile` tool), change the one setting there, and fly one pack on each. TPA, D and D max, dynamic idle and the D-term filters are per PID profile; check others with `get`. Each arming writes a new log with its own header, so the two flights can be compared directly.

## Getting the logs off the quad

The pilot does not have to copy logs by hand or touch the quad. `scripts/fetch_logs.py` reads the logs over the serial port the quad is already plugged into, the way the Configurator's "Save flash to file" does. The quad keeps running: no reboot and no replug.

**Every fetched log is stored with the config it was flown with**: the output of `diff all`, saved as `diff_all.txt` in the same folder. That only holds if the logs are fetched before any setting is changed, so after a flight the order is always fetch first, change second.

1. **Say what you are doing.** Reading changes nothing on the quad, so it needs no confirmation. It takes about 20 seconds per megabyte of log.
2. **Free the serial port.** Call the MCP `disconnect_flight_controller` tool (or have the pilot close the Configurator). Only one program can talk to the port at a time.
3. **Fetch.** Run `python -m scripts.fetch_logs --port <serial port>`. It reads `diff all` over the CLI, leaves the CLI without a reboot, reads the used part of the flash, splits it into one file per arming and stores the logs it does not already hold in `logs/<craft>/<date>/<time>/` under the current folder (craft name from the log header; `--craft` or `--dest` to override), with `diff_all.txt` beside them. Keep `logs/` out of git.
4. **Reconnect** the MCP server with `connect_flight_controller` if the session goes on.
5. **Review.** Run `flight_review` on the new log, with `--compare` against the previous one.

**Boards that log to an SD card** have no flash to read this way; the script says so. For those, run `python -m scripts.fetch_logs --port <serial port> --msc`. It saves `diff all`, sends the CLI command `msc`, which reboots the board as a USB drive, and copies from the drive. The board stays a drive until it is unplugged and plugged in again (ejecting is not enough), so get a yes first and ask for the power cycle afterwards.

If the script cannot use the port at all (Windows, or no serial access): with the MCP server, call `cli_diff`, write its output to a file unchanged, send `msc` with `cli_exec`, and run `python -m scripts.fetch_logs --config <file>`. Without the MCP server, ask the pilot to paste `diff all` from the Configurator CLI tab and then either type `msc` there or use the Blackbox tab, "Save flash to file".

If a setting was changed between the flight and the fetch, the diff is no longer the config as flown. Put the changed values back in the saved file and say so in a comment line at the top (`#` lines are ignored by the CLI), or do not save it. The log header also records the tune as flown: `flight_review --compare` lists every header setting that differs between two logs.

To save the current config without fetching anything: `python -m scripts.fetch_logs --port <serial port> --diff-only --dest <folder>`. This leaves the quad running.

What to know:

- Each arming writes one file (`btfl_001.bbl`, `btfl_002.bbl`, and so on). A file of a few kilobytes is an arm and disarm on the ground: use the large ones. `btfl_all.bbl` is the whole flash in one file and is skipped unless `--all` is given.
- File dates are meaningless on a quad without GPS or a clock. Go by file number and size.
- Fetching does not erase anything. Erasing is a separate step that needs its own yes (`erase_blackbox_logs`, straight after a fresh connect). A full flash records nothing on the next flight, so offer to erase once the logs are safely copied.
- The flight controller sometimes loses a reply while the flash is read. The script asks again, up to 8 times per block, and stops with an error, saving nothing, if a block never arrives. A short pause in the progress lines is normal.
- "The flash holds no logs" means the flash is empty: nothing was recorded, or it was erased.
- With `--msc`, if no drive appears, the firmware was built without mass storage (`help msc` lists nothing) or there are no logs. Fall back to the Configurator Blackbox tab. A board that logs to an SD card presents the card itself, and the script also looks in its `LOGS` folder.
- Tested on a board with onboard flash (Betaflight 2026.6.2, macOS). The serial read needs macOS or Linux.

## Step 7: judge the result

1. Run `flight_review <new> --compare <old>`. First confirm from "What changed between the logs" that the intended setting, and only that setting, differs.
2. Compare the figure you predicted. Flights differ from one another: treat a change under about 15% as no change unless it repeats in another flight.
3. Check the cost column: motor dither, D level, and the pilot's report on motor heat.
4. Put the pilot's sentence beside the numbers.

| Numbers | Pilot | Do |
|---------|-------|----|
| Better | Better or no worse | Keep. Offer a further step in the same direction if the cost allows, or move to the next candidate |
| No change | No change | Revert (fewer departures from a known state), move to the next candidate, and say the hypothesis was not supported |
| Better | Worse | Revert. The metric is missing something; ask what felt worse and look for it in the log |
| Worse | Either | Revert. Say plainly that the change did not work and what that rules out |
| Mixed, or flights not comparable | | Say so, keep the setting, and ask for one more flight of the same kind |

After the verdict, update the table and name the next candidate from step 3 with one line on why it is next.

## When to suggest a chirp flight

A chirp flight (the firmware injects a frequency sweep; see `chirp-tuning.md`) gives stability margins that can be trusted, which an ordinary log cannot. Suggest it when:

- two or three single-change flights have not settled the question, or
- the next decision depends on a margin, and the review marks the estimate as weak, or
- the pilot wants the tune taken as far as it can go.

Offer it alongside a recommendation from the ordinary log, never in place of one. Many pilots will not want to fly a test pattern, and the ordinary log always supports some next step.

## Reading flight_review

| Section | What it is | Trust |
|---------|-----------|-------|
| Landed with logging on | A line under the file name when the log ran on after touchdown, with where the review stops and how much it left out | Detected from throttle, accelerometer and gyro. Checked on synthetic landings and against five real logs that end in the air; not yet seen on a real landing |
| Tune as logged | Settings from the log header in CLI names, with the firmware default where they differ | Exact. Defaults shown are for 2025.12 and later |
| What stands out | Plain statements of evidence with their numbers | A starting point for step 3, not advice |
| Throttle use and motor headroom | Share of time in each throttle band, with a motor at its cap or floor, and with one motor at the cap while another is at the floor; slowest motor speed below 15% throttle | Measured. A motor at the cap alone costs thrust, not control. "Cap and floor at once" means the commands filled the motor range: noise if motor dither is high in that band, lost control if it is low. Under-counts when sag compensation or dynamic idle is on |
| Stick-still wobble | Error between 10 and 100 Hz, by throttle band, counting only samples with the sticks under 100 deg/s for 0.3 s either side; D level; motor dither above 150 Hz; any distinct peak | Measured. Needs about five seconds in a band to count; the "still" column says how much there was. Motor dither and D level are comparable only between logs at the same logging rate |
| Wobble after throttle-up | Wobble in the half second after throttle rises from under 15% with the sticks still, against ordinary stick-still flight | Measured. The figure to track for propwash. Needs three such throttle-ups; says nothing about shake at the end of a flip or turn |
| Worst stick-still moments | The six largest wobble bursts, their frequency, what throttle did in the 0.3 s before and how slowly the slowest motor was turning | Single events. Use them to find places to look at, never as the figure to check a change against |
| Stick tracking | Delay and error between stick command and rotation | Measured, on the parts of the flight with stick movement |
| Loop estimate | Controller response (measured from the logged P, I and D terms) and airframe response (estimated from stick movements), giving crossover, phase margin and disturbance peak; what-if rows | Unvalidated on ordinary logs. It may help rank candidates against each other. Rows marked weak or with a `?` rest on little stick energy. Marked NOT TRUSTWORTHY (fewer than 40 stick-still windows, or no crossover at any throttle): ignore it, and `--compare` skips it. Put it under "How sure I am", never under "Why I suggest it". Only a chirp log gives margins to rely on |
| Event window (`--event`) | Raw traces every 10 ms around one moment | Measured. One event; use it to see what a twitch is, not how often it happens |
| Before and after | Setting differences and the same figures for two logs | Measured, subject to how alike the flights were |

Terms to explain when you use them: **phase margin** is how far the control loop is from sustained oscillation; under about 30 degrees a knock tends to ring. **Disturbance peak** is how much the loop amplifies a disturbance at its worst frequency; near 1.5 is comfortable and above 2 it rings. **Crossover** is the frequency up to which the loop actively corrects.

## Mistakes this method exists to prevent

- Five changes in one flight. The flight was worse and nothing could be learnt from it.
- A list of settings with no explanation, so the pilot could not judge any of them.
- No statement of what to expect, so the pilot could not tell whether a change had worked.
- Changing a setting the pilot had chosen on purpose, feedforward for example.
- Blaming the change that looked most likely without checking the log.
- Calling a motor at its cap "saturation" when the mixer had kept the correction.
- Counting the moment after a stick move as stick-still, and reading the end of a flip as propwash.
- Building a finding on six worst moments when an average over the flight said otherwise.
- Reverting to the start and stopping. Reverting is half a step; the other half is the next candidate.
- Quoting a phase margin from an ordinary log as if it were a measurement.
