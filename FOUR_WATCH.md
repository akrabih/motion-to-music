# Four watches, one MRT2 instrument

From the `motion-to-music` folder on the Apple Silicon Mac, run:

```bash
git pull --ff-only && bash run-four-watch.command
```

This installs an isolated Python environment, runs the mapping/transport tests,
finds existing exported MRT2 resources, builds a pinned local MRT2 variant, and
opens its Collider surface plus a four-watch dashboard. **First launch compiles
native dependencies and can take a long time** and needs internet/disk space.
Subsequent launches reuse the signed app. There is no paid API or cloud inference.

## Original setup checkpoint

Original repository commit: `94beb2e1f4f9d19b6575772d8e42ac5d99362a28`.
Backup branch: `backup/two-watch-before-four-watch-2026-11-10`.
The original `python -m motion_music` instrument, firmware and its launcher remain
available. The new app has its own bundle ID (`org.motiontomusic.collider`) and
lives in `~/Library/Caches/motion-to-music/`; installed Jam/Collider apps and their
preferences are not replaced. Close installed Jam/Collider to avoid running
extra inference sessions, and close the original watch receiver before launch:
a watch must not be held by two receivers.

## Confirmed mapping

| Watch name | Limb | Mapping |
| --- | --- | --- |
| M5StickC-IMU-01-L | Left hand | Sideways tilt moves white blob in X; forward/backward tilt moves it in Y |
| M5StickC-IMU-01-R | Right hand | Sideways selects a C-major melody note; forward locks/holds that note |
| M5StickC-IMU-00-L | Left leg | Sideways selects a C-major diatonic chord; forward locks/holds that chord |
| M5StickC-IMU-00-R | Right leg | Forward strengthens note guidance, backward weakens it; sideways unused |

Left hand behaves like a joystick: neutral holds the current blob position,
stronger tilt moves faster, and forward moves up on screen. It has a dead zone
and stops at the canvas edges. It does not estimate absolute position in space.

Right hand and left leg select **only while released**. Forward tilt of about
18 degrees latches the selected note/chord. Sideways changes are ignored while
held. Return to within about 9 degrees of neutral to release and select again.
The default melody is C4–C5. Chords are C, Dm, Em, F, G, Am, Bdim, voiced below
the melody. These are input notes to a generative model, not a guarantee of a
literal piano timbre or exact synthesized notes in the output.

Right leg smoothly maps note guidance from 0 to 5, with 2.5 at neutral. Style
prompt guidance remains independent. This is not an audio crossfade between
Jam and Collider. The same MRT2 engine receives both prompt blending and the
combined held note/chord set. Jam does not need to run at the same time.

## First play

1. Wear the watches in the exact positions above and power all four on.
2. Run the single command. Allow Bluetooth for Terminal/Python if macOS asks.
3. Hold all limbs comfortably still for 1.5 seconds after their readings start.
4. Wait for each watch's **READY** and **MODEL + BRIDGE READY** in the dashboard.
5. Return the note/chord limbs to neutral, then tilt forward to play.
6. Edit/add prompt balls in **Motion Collider**. Initial prompts match the
   supplied screenshot: accordion, ambient pad, and reverberant electric guitar.

The app starts generating once MRT2 is ready and at least one real watch has
calibrated. Missing devices stay visibly unavailable, with no simulated fallback.
The default is the Small model when found, to give the four-watch performance
more compute headroom. If only Base is installed it uses Base.

## Controls and recovery

| Dashboard key | Action |
| --- | --- |
| 1 / 2 / 3 / 4 | Select left hand / right hand / left leg / right leg |
| X / Y | Flip selected watch's sideways / forward direction, then recalibrate |
| R | Recalibrate selected watch |
| C | Recalibrate all watches |
| Space | Pause/resume; return note/chord limbs to neutral before retriggering |
| Esc | Silence and pause |
| W | Retry all Bluetooth connections after checking watch power/range |
| Close dashboard | Stop receiver and its child MRT2 process |

Direction flips are saved in `.four-watch.json`. Calibration is per watch and
requires stillness; moving during calibration leaves it silent. Each stale
watch releases its own notes after 0.8 seconds. Loss of the Python-to-MRT2
heartbeat independently releases all notes and pauses native audio after 0.8
seconds. After a bridge interruption the dashboard stays paused until Space.
A note shared by melody and chord remains held until both owners release it.
Transport during a watch session is controlled from the dashboard.

## Requirements and diagnostics

- Native ARM Python 3.9–3.13 and macOS 14+ on Apple Silicon.
- Xcode with a usable Metal compiler (`xcrun --find metal`). Installing the
  prebuilt Jam app alone does not install a compiler.
- Git and Node/npm; the launcher can install Node using an existing Homebrew.
- Existing exported `.mlxfn` model **and its `_state.safetensors` sidecar**, plus
  MusicCoCa/SpectroStream resources downloaded by MRT2.
- Four uniquely named watches running the existing v2 firmware. No new firmware
  packet layout or role values are required; identity uses both pair ID and L/R.

If assets are in custom folders, prefix the same launcher command with paths:

```bash
MOTION_MODEL="/path/to/mrt2_small.mlxfn" MOTION_RESOURCES="/path/to/resources" bash run-four-watch.command
```

`--check` checks prerequisites without building/connecting. `--demo` uses clearly
labelled simulated watches but still uses real local MRT2 inference; never use
DEMO as evidence that Bluetooth works. Both are optional launcher arguments.

Setup/build log: `~/Library/Logs/motion-to-music/four-watch-launch.log`.
Native app log: the path printed at startup, under its cached `build` directory.
Check the native app audio settings if generation is running but audio is absent.
It uses the system audio output; the MRT2 engine runs at 48 kHz.

## Validation and limitations

Automated tests exercise calibration, the exact limb/name assignments, locked
notes/chords, guidance, stale streams, pause/reconnect behavior, overlapping
notes, UDP authentication/acknowledgements/heartbeat expiry, asset discovery,
and a real Python dashboard loop against a separate UDP protocol fixture.
The original two-watch tests are retained. All 77 tests pass, and the patched
Collider TypeScript/Vite production build passes. Test fixtures do not run inference.

The upstream patch is pinned to Magenta commit
`694a545e4ba0b88bf1150137b129582166d3e07f`; every patch anchor is checked before
building. Native macOS compilation, inference/audio and four simultaneous BLE
connections require an actual Apple Silicon Mac and watches and were not
verified in the Linux development environment. Passing Python tests is not
proof that the native build or hardware performance works. Acceleration-only
orientation estimates can be disturbed by vigorous motion; calibrate at your
actual wearing angle and test deliberate tilts first.
