# motion-to-music

**Four watches → MRT2 Jam.** From this folder on your Apple Silicon Mac,
run `bash run-four-watch.command`.

00-L changes style on each left-foot landing. 00-R advances chords through
C → Am → F → G on right-foot landings. 01-R waves play a melody matched to the
current chord; 01-L waves conduct note adherence with smooth, bounded expression.
Chaos and Volume stay manual. Briefly settle each watch, then dance.
See [the four-watch guide](FOUR_WATCH.md) for setup, controls and verification.
The launcher builds a separate Jam app and uses your saved Jam model selection.

The previous all-tilt version is saved at GitHub tag
[`checkpoint-2026-11-17`](https://github.com/akrabih/motion-to-music/tree/checkpoint-2026-11-17).

The original two-watch setup is preserved at commit
[`94beb2e`](https://github.com/akrabih/motion-to-music/commit/94beb2e1f4f9d19b6575772d8e42ac5d99362a28)
and branch `backup/two-watch-before-four-watch-2026-11-10`.
The instructions below continue to describe that original mode.


A directly played instrument for **two LilyGo T-Watch 2020 watches**:
**left hand plays melody; right hand plays chords**. Tilt sideways to select,
tilt forward to sound the selection, and return toward neutral to release it.
Each hand controls its own sound independently.

There is no automatic chord progression, arpeggiator, bass, drum pattern, or
random note generation. The built-in synth sustains the notes you choose.
Demo mode explicitly simulates both hands; it is never substituted for missing
watch data.

## Start and play

Sound is produced by the **Mac's selected audio output**, not the watch speakers.
Click **TEST SOUND** (T) to hear a short tone without needing watch input. The
footer shows the output device and audio level. If the output is External
Headphones, listen there or change the Mac's audio output before restarting
the app. You can also select an output explicitly with `--audio-device` below.
The banner explains when local sound is muted, paused, or at zero volume.
The local `.motion-music.json` file can save an `audio_output` device name.
Its current value is `null`, so the app follows the Mac's default output.
A command-line audio-device selection overrides that preference.
TEST SOUND bypasses watch calibration and musical
pause, while respecting local mute and volume; Esc stops it immediately.

If you control the Mac through Apple Screen Sharing, audio must also reach
your viewing device. On the viewing Mac, open Screen Sharing > Window >
Connections > All Connections, click the connection's Info button, and select
High Performance if supported. Reconnect, then restart this instrument so it
opens the session's current default audio output. High Performance supports
stereo audio and requires compatible Apple silicon Macs with macOS 14 or newer.
Standard VNC screen viewing alone is not a verification of audio forwarding.
See [Apple's screen-sharing audio options](https://support.apple.com/guide/mac-help/mchl1883115d/mac)
and [connection settings](https://support.apple.com/guide/mac-help/mchl67d5398b/mac).

Double-click **Start Motion Music.command**, or run from the project folder:

```sh
.venv/bin/python -m motion_music
```

For a new installation on a Mac with Python 3.9–3.13:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

1. Wear the watch named **M5StickC-IMU-01-L** on your **left** wrist and
   **M5StickC-IMU-01-R** on your **right** wrist. Their screens show L and R.
2. Power on both watches and click **CONNECT BOTH** (or press W). Stop any
   other receiver, including `helo.py`, that might hold a watch connection.
3. Hold both wrists comfortably still for 1.5 seconds after readings begin.
   Each panel calibrates independently and then shows **READY / SILENT**.
4. Tilt your left wrist sideways to select a melody note. The highlighted tile
   shows the exact note. Tilt it forward about **18°** to sound that note.
5. Return that wrist toward its calibrated neutral position, below about
   **9°**, to release the note. You set the note's duration yourself.
6. Use the right wrist the same way to select, sound, and release a chord.
   You can hold a chord with the right hand while playing melody with the left.
7. While a hand stays forward, tilting sideways changes its held note or chord.
   A deeper forward tilt increases that hand's expression.

After a disconnect, pause, or emergency silence, return the wrist to neutral
before tilting forward again. This prevents an old forward pose from sounding
unexpectedly when a connection returns.

If the direction feels reversed for the way a watch is worn, use its panel's
**FLIP LEFT/RIGHT** or **FLIP FORWARD** button. These settings affect only that
hand. Use **CALIBRATE** after changing wrist position or strap orientation.
Calibration that detects movement leaves the hand silent and asks you to retry.

## Understand the window

The **left panel** is the melody instrument and the **right panel** is the chord
instrument. Each shows:

- Its watch name, packet rate, battery, connection/calibration status.
- The **selected note or chord**, the individual notes it contains, and a strip
  of available selections. Selecting a tile by tilt does not itself start sound.
- **SOUNDING** when that hand is holding notes; **READY / SILENT** when calibrated
  and waiting for a forward gesture.
- A **FORWARD GATE** meter with release/start threshold marks. Forward movement
  beyond the start mark opens the gate; returning below the release mark closes it.
- Per-hand calibration and direction controls.

The note strips are ordered from low tilt to high tilt. In the default **C MAJOR**:

| Hand | Sideways tilt selects |
| --- | --- |
| Left / melody | C4, D4, E4, F4, G4, A4, B4, C5 |
| Right / chords | C, Dm, Em, F, G, Am, Bdim |

A chord is a set of notes played together: selecting C plays C–E–G when you
open the right-hand gate. The app shows the exact voiced notes alongside the
chord name. Tilt to another chord while holding forward to change that chord.

**KEY** cycles through all twelve keys. **MAJOR / MINOR** changes the scale and
its matching chords. **OCT − / OCT +** shift the melody register. **TRIAD / 7TH
CHORDS** changes the chord size; **INVERSION** changes which chord note is lowest.
**RANGE** chooses how far sideways you tilt to traverse the strip: ±30°, ±45°,
or ±60°. The default is ±45°.

**HELP** (H) opens playing instructions inside the window. **DEMO** lets you
see independent simulated selection and gate gestures without connecting hardware.

## Buttons and keyboard

| Control | Action |
| --- | --- |
| Left watch A / short side-button press | Melody octave up |
| Left watch B | Melody octave down |
| Right watch A / short side-button press | Cycle chord inversion |
| Right watch B | Switch triads / seventh chords |
| W / D | Connect or retry both watches / start labeled demo |
| C | Calibrate both hands; each panel also has its own calibration button |
| K / S | Cycle key / switch major and minor |
| Up / Down | Melody octave up / down |
| I / 7 | Chord inversion / triads and sevenths |
| Space | Pause or enable both parts; neutral is needed before the next sound |
| Esc / SILENCE | Silence both parts and pause |
| M | Mute the local synth; MIDI continues |
| T | Test local audio without Bluetooth or MIDI |
| [ / ] | Lower / raise local synth volume |
| R | Start recording / stop and save |
| H / F1 | Show or close in-app help |

The watch's central **OFF** control retains its firmware shutdown function.
It is not a musical trigger. The controls no longer switch scenes or launch
automatic patterns.

If a watch stops sending valid data for 0.8 seconds, only its own notes are
silenced. The other hand continues. Connection failures remain visible; press
W after correcting the problem to retry both watches.

## Record and export

Press R to record and press R again to save a timestamped folder in `recordings/`:

- `performance.mid`: both independently played MIDI parts and expression events.
- `motion.csv`: samples with watch timestamps, acceleration, role, buttons,
  battery, **hand**, and **device** labels, so the streams remain distinguishable.
- `session.json`: musical events, duration, and whether the source was real or demo.

Currently held notes are captured when recording starts. Switching sources or
closing the app saves an active recording. This records the instrument's MIDI
and sensor inputs, not another application's audio.

Render a saved performance through the built-in synth:

```sh
.venv/bin/python -m motion_music --render recordings/YOUR_SESSION/session.json
```

Export a reproducible **simulated two-hand** performance without audio hardware
or Bluetooth; this also creates `preview.wav`:

```sh
.venv/bin/python -m motion_music --render-demo 24
```

MIDI uses fixed 120-BPM metadata solely as a timebase for the exact performed
seconds. There is no musical tempo clock driving notes in this instrument.

## Use Ableton Live or Magenta

The app exposes a virtual CoreMIDI port named **Motion to Music**:

| MIDI channel (1-based) | Directly played output |
| --- | --- |
| 1 | Left-hand melody |
| 2 | Right-hand chords |

Both channels send note on/off, CC11 expression, CC74 brightness, and CC10 pan.
There are no bass or drum channels in the direct-control instrument. Program
changes initialize the local lead/pad voices; external instruments may respond
to them by changing patches.

For **Ableton Live**, enable Track for the Motion to Music input in
**Settings > Link, Tempo & MIDI**. Create two MIDI tracks, load your desired
instruments, select Motion to Music as each input, and choose channel 1 for
melody and channel 2 for chords. Set Monitor to In. Press M here to hear only
Ableton's instruments. Enable Remote only if you want to map CC controls;
MIDI clock/Sync is unnecessary.

For **MRT2 - Jam**, load your model and select Motion to Music under MIDI INPUT.
Start generation there and press M here to mute the local synth. Magenta chooses
its generated audio and adds its own latency; its auto-strum/gate settings can
change how faithfully it follows your attacks. Use the local synth or a DAW
instrument when you want the direct note timings demonstrated by this app.
The project does not download model weights or itself run an AI model.

Both Ableton Live 12 Suite and MRT2 - Jam were found installed on this Mac.
Setup references: [Ableton MIDI setup](https://help.ableton.com/hc/en-us/articles/360011853159-MIDI-controllers-FAQ),
[Magenta RealTime 2](https://magenta.tensorflow.org/magenta-realtime-2).

## Connection and diagnostics

Both real watches were verified connected and clock-synced concurrently, with
successful independent calibration and roughly 44–48 readings per second each
during a sustained test. For your current session, verify **each panel's own
packet rate and READY state**; a working left watch or demo is not proof that
the right watch is connected.

Allow Bluetooth access for the application running Python. If Bluetooth reports
it is off while macOS shows it on, check **System Settings > Privacy & Security >
Bluetooth**, stop another receiver, and retry from Terminal. The watch screen
changes from `ADVERTISING` to `CONNECTED` and `SYNCED` on a successful connection.

To use other advertised names:

```sh
.venv/bin/python -m motion_music --watch --left-name M5StickC-IMU-02-L --right-name M5StickC-IMU-02-R
```

`--name` remains an alias for `--left-name`. Names must identify different watches;
duplicate names are rejected rather than assigning the same device to both hands.
A missing watch leaves its own part unavailable while the other can connect.

Other options:

```sh
.venv/bin/python -m motion_music --demo --headless --no-audio --no-midi --duration 10
.venv/bin/python -m motion_music --no-audio
.venv/bin/python -m motion_music --list-audio
.venv/bin/python -m motion_music --audio-device 3
```

`--no-audio` retains MIDI and the display; `--no-midi` disables the virtual port.
Use the current output-device index from `--list-audio`. Headless mode prints
separate readiness, packet rate, selection, and gate state for each hand.

The existing firmware sends XYZ acceleration in g (gravity included), zeroed
gyro values, timestamps, role, A/B flags, and battery in 36-byte v2 packets.
No firmware changes are needed for the two named watches. Tilt is estimated
from filtered gravity, so fast acceleration can distort it; comfortable,
deliberate tilts work better than shaking. The stream does not provide reliable
absolute position or yaw.

For raw readings, stop the instrument first and run one receiver:

```sh
.venv/bin/python helo.py --name M5StickC-IMU-01-L --duration 10
```

Run the tests:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

