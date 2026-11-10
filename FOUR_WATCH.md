# Four watches → MRT2 Jam

From the project folder on your Apple Silicon Mac:

```bash
bash run-four-watch.command
```

The launcher opens **Motion Jam** (the MRT2 Jam interface) and a watch dashboard.
It uses your saved Jam model selection and starts with your existing Jam
settings. A separate app in your user cache receives the watch controls;
your installed Jam application remains available.

## Watch mappings

All four controls use **sideways tilt**. Forward/backward tilt has no musical
mapping. Hold all watches still for 1.5 seconds to calibrate, then return them
to neutral before playing.

| Watch | Tilt right | Tilt left | At neutral |
| --- | --- | --- | --- |
| **M5StickC-IMU-01-R** | Play the next higher piano note | Play the next lower piano note | Release the piano key; keep the selected pitch |
| **M5StickC-IMU-00-R** | Increase Jam **Volume** | Decrease Jam **Volume** | Hold the volume |
| **M5StickC-IMU-01-L** | Press the **next style** arrow | Press the **previous style** arrow | Keep the selected style |
| **M5StickC-IMU-00-L** | Increase **Notes strength** | Decrease **Notes strength** | Hold Notes strength |

01-R steps through **C4, D4, E4, F4, G4, A4, B4, C5** and highlights the
corresponding key in Jam. One tilt steps once; holding the tilt repeats every
0.4 seconds. Each note lasts up to 0.28 seconds, and neutral releases it.
01-L uses Jam's actual preset arrows, including the current Jam/Solo preset
list. Holding a tilt repeats every 0.9 seconds. It changes the preset text,
not the Style strength slider. If you've typed “saxophone”, the arrows move
from the current preset-list position just as clicking them does.

Volume changes gradually between −60 and 0 dB. Notes strength changes gradually
between 0 and 5; this is the **Notes** slider, rather than a number of notes or
a chord selector. When those watches are neutral, manual slider changes in Jam
are picked up by the dashboard, so the next tilt starts at the displayed value.

The piano is the note input to the generative Jam model. Its sound follows the
selected style; a saxophone style can produce saxophone-like output from the
piano keys. Jam/Solo mode and the Style strength slider remain available in Jam.

## Start testing

1. Close other watch receivers and earlier Jam/Collider sessions.
2. Turn on all four watches with the exact names above and run the command.
3. Allow Bluetooth for Terminal/Python if macOS asks.
4. Hold still until each watch says **READY** and the banner says
   **JAM MODEL + BRIDGE READY**.
5. Tilt 01-R right/left to play. Test Volume with 00-R, style arrows with 01-L,
   and Notes strength with 00-L.

If a watch's right/left direction is reversed, select its dashboard panel with
**1–4**, press **X**, then hold still to recalibrate. The flip is saved locally.
Missing watches stay visibly unavailable; there is no simulated fallback.

## Controls and recovery

- **Space** pauses/resumes; **Esc** silences and pauses.
- **C** recalibrates all watches; **R** recalibrates the selected watch.
- **W** retries all Bluetooth connections.
- Jam's **Play/Pause** button also controls the watch session.
- Closing the dashboard stops its receiver and child Jam process.

After pause, calibration, or a connection loss, return a watch to neutral before
using it again. A stale watch stops affecting its control after 0.8 seconds;
a lost piano watch releases its key. Loss of the Python/native heartbeat also
releases keys and pauses Jam after 0.8 seconds. Resume with Space after recovery.

## Setup and logs

Requires native ARM Python 3.9–3.13, macOS 14+, Xcode with a working Metal
compiler, Git, and existing MRT2 resources and exported model files (including
the `_state.safetensors` sidecar). Node is installed into the user cache with a
verified checksum if it is missing. The first build compiles a pinned upstream
Jam variant; subsequent runs reuse it.

The saved Jam model wins when available. Otherwise the Small model is preferred.
Custom paths can be supplied without changing your installed apps:

```bash
MOTION_MODEL="/path/to/model.mlxfn" MOTION_RESOURCES="/path/to/resources" bash run-four-watch.command
```

`--check` checks prerequisites without building or connecting. `--demo` uses
clearly labelled simulated watches with real Jam inference; it is not a
Bluetooth test.

Launcher log: `~/Library/Logs/motion-to-music/four-watch-launch.log`.
The native log path is printed at startup. Terminal logs identify each watch
as it connects, calibrates, or loses its stream.

## Verification

84 automated tests pass. Native Jam compilation, the TypeScript/Vite interface
build, code signing, model loading, authenticated bridge readiness, Volume,
Notes strength, next/previous preset navigation, repeated snapshot handling,
and piano note on/off have been exercised on this Mac. The native smoke test
uses simulated controls and does not verify Bluetooth or audible output:

```bash
# Close the watch session first.
.four-watch-venv/bin/python tools/check_jam.py
```

All four real watches connected concurrently and reached READY on this Mac.
Physical tilt directions and audible output still need a live play test.
Acceleration-based tilt estimates can be disturbed by vigorous
motion; calibrate in the actual wearing position and start with deliberate tilts.

The original two-watch instrument remains available with
`.venv/bin/python -m motion_music` at commit
`94beb2e1f4f9d19b6575772d8e42ac5d99362a28`.
