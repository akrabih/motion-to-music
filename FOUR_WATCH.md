# Four watches → Motion Jam

Run `bash run-four-watch.command` from the project folder. The launcher opens
the watch dashboard and the isolated Motion Jam app with your saved model.

## Final performance mapping

| Watch | Wear it on | Gesture | Musical result |
| --- | --- | --- | --- |
| M5StickC-IMU-00-L | Left ankle/foot | Lift and land | Next actual Jam style preset, once per detected landing |
| M5StickC-IMU-00-R | Right ankle/foot | Lift and land | Next chord: C → Am → F → G → C |
| M5StickC-IMU-01-R | Right wrist | Wave like a conductor | Separate melody attacks; wrist direction selects notes from the current chord |
| M5StickC-IMU-01-L | Left wrist | Wave gently or energetically | Smooth note adherence: gentle movement lets Jam interpret more freely; stronger movement follows the dancer's notes more closely |

Left-foot landings change the actual style text, for example from Dubstep Wobble
Bass Synth to the next preset. They never select a chord. Right-foot landings
never select a style. Impact strength no longer chooses the chord: each right
landing advances a predictable progression. The chord stays held until the next
right-foot landing, a disconnect, pause, or silence. Melody notes match the
current chord, so the two musical parts stay related.

There is no separate jump command. Landing on both feet performs both ordinary
foot actions: one style change and one chord change.

The hands use movement intensity for conducting, rather than requiring a held
left/right pose. Right-hand waves play notes with a 0.22 second duration and
roughly 0.32–0.42 seconds between attacks. Stronger movement makes that cadence
slightly faster. Direction selects among the chord tones. A hand held still
stops generating melody after the motion filter settles.

Left-hand movement changes Notes strength smoothly within 2.5–4.0 and returns
toward 2.5 at rest. It does not change volume, style, or Chaos. **Volume and
Chaos remain manual Jam controls**. Notes strength is owned by the left hand
while it is connected, armed, and enabled. Jam/Solo mode can affect how the
model interprets this guidance.

## Start playing

1. Close other watch receivers. Turn on the four watches with the names above.
2. Run the launcher and allow Bluetooth if requested.
3. Briefly settle hands and feet (about a tenth of a second) to arm them.
   There is no long stillness calibration that can leave an instrument blocked.
4. Wait for **JAM MODEL + BRIDGE READY**.
5. Lift and land the left foot: watch the style text change.
6. Lift and land the right foot: watch the chord label and piano keys change.
7. Wave the right hand for melody; wave the left hand for expression.

The dashboard displays each sensor's packet rate, foot acceleration, landing
counts, current chord/style action, and hand wave energy. The log records each
recognized foot landing. Acceleration-based estimates cannot track absolute
hand position; vigorous rotations also contribute to movement estimates.

The default foot threshold is **1.3 g**, including gravity. A landing requires a
rapid increase of at least 0.2 g within 80 ms. A foot must settle near 1 g for
80 ms to re-arm, and triggers on the same foot are at least 280 ms apart to
reject bounce. No firmware change is needed. A disconnected/missing watch
remains unavailable; there is no simulated fallback.

## Controls

- **Space**: pause/resume. **Esc**: silence and pause.
- **1–4**: select a watch. **R**: reset selected sensor reference. **C**: reset all.
- **[ / ]**: lower/raise foot threshold (1.3–3.0 g); saved locally.
- **W**: reconnect watches.
- Jam's Play/Pause also controls the watch session.
- Closing the dashboard stops its receiver and child Jam app.

After pause/reconnect, settle each watch briefly before performing again.
Streams over 0.8 seconds old stop controlling music and release their notes.
Foot/hand sample gaps over 120 ms require re-arming. The native heartbeat
watchdog releases notes and pauses audio if the controller disappears.

## Setup and verification

Requires native ARM Python 3.9–3.13, macOS 14+, Xcode/Metal compiler, and existing
MRT2 resources and exported model files including their `_state.safetensors`
sidecars. The launcher reuses its isolated native build and your saved model.
Use `--check` for prerequisites; `--demo` explicitly simulates watch movements.

```bash
bash run-four-watch.command --step-threshold 1.3
.venv/bin/python -m unittest discover -s tests -v
# Close the watch session before running the real native smoke test:
.four-watch-venv/bin/python tools/check_jam.py
```

Custom resource/model locations can be supplied through `MOTION_MODEL` and
`MOTION_RESOURCES`. Logs are in
`~/Library/Logs/motion-to-music/four-watch-launch.log`; the native startup log
path is also printed there.

Tests cover independent style/chord landings, debounce, progression, sustained
harmony, chord-matched melody, bounded conducting expression, pause, disconnect,
and the rendered controller/UDP loop. The native smoke test verifies actual
preset navigation and engine controls using simulated data. Audible results
and physical wearing still require a live dance test: Jam is generative and
can interpret the note inputs with its own latency and musical choices.

The earlier all-tilt version is saved at GitHub tag
[`checkpoint-2026-11-17`](https://github.com/akrabih/motion-to-music/tree/checkpoint-2026-11-17).
The original two-watch mode remains available with `.venv/bin/python -m motion_music`.
