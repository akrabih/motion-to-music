# Motion to Music

## Tilt to Tune

Play a melody with two wrist sticks and a quiet backing pattern. This mode
uses a local plucked synth, so each button release plays the selected pitch
directly. Use the existing left and right M5StickC Plus2 firmware.

```sh
bash run-sticks.command --tilt
bash run-sticks.command --tilt --demo
```

In demo mode, **Left/Right** plays the adjacent scale note, **Enter** repeats
the current note, and **K** cycles the key. With sticks, wait until both
show **Receiving**. **W** reconnects, **Space** mutes or unmutes, and **Esc**
closes the instrument.

| Control | What it does |
| --- | --- |
| Right A button | Press to start at the last selected note. Twist right to go up or left to go down. Release to play the highlighted note. |
| Right A tap | Plays the same note again. Reposition freely with the button up. |
| Left A tap | Cycles C major → E minor → F minor → C major. The current scale degree carries over to the new key. |
| Left wrist movement | Stronger movement speeds up the quiet backing pattern. As you settle, the tempo drifts back toward 80 BPM. |

```mermaid
stateDiagram-v2
    [*] --> Ready
    Ready --> Selecting: Press right A
    Selecting --> Selecting: Twist through scale notes
    Selecting --> Ready: Release and play highlighted note
```

| Key | Scale, bottom to top |
| --- | --- |
| C major | C · D · E · F · G · A · B · C |
| E minor | E · F♯ · G · A · B · C · D · E |
| F minor | F · G · A♭ · B♭ · C · D♭ · E♭ · F |

**First phrase:** In C major, tap right A to play **Do**. Press again, twist
right **14°**, and release on **Mi**. Tap again to repeat **Mi**. The screen
shows your signed twist, the note highlighted for release, the key and tempo.
The scale extends one octave below and two octaves above the starting tonic.
At either end the selection stops at the last available note.

**Tuning:** Edit `degrees_per_step` in [tilt.yaml](tilt.yaml) (initially **7°**).
The twist rounds to the nearest step in either direction. The threshold is
halfway between adjacent steps, with ties rounding away from zero. For
example, at the default setting, 12° through 16° all move two steps.
Use `--degrees` for a one-run override. Pick the gyro axis that responds most
to your wrist twist (the default is X), and use `--invert` if a right twist
lowers the pitch in your grip.

```sh
bash run-sticks.command --tilt --degrees 7 --axis x
bash run-sticks.command --tilt --axis y --invert
```

The right stick integrates signed gyro readings while A is held, with a small
rate dead zone. The left stick smooths changes in acceleration magnitude into
a tempo control. The backing plays a repeating root–fifth–third–fifth pattern
in the selected key, around 80–128 BPM. To play along with a recording, select
its key. Some melodies also use notes outside that key's scale.

### Play with Magenta accompaniment

```sh
bash run-sticks.command --tilt --magenta
bash run-sticks.command --tilt --magenta --demo
```

This mode uses the same Apple Silicon Mac, MRT2 model and resources as the
Magenta Jam launcher below. It starts a separate Motion Jam window. Wait for
**Magenta accompaniment** on the Tilt to Tune dashboard.

Play the tune with the right stick as usual. Every release still sounds
immediately through the local synth and also sends the pitch to Jam.
The left wrist's tempo controls the spacing of low notes used to guide the
backing. The default Jam prompt asks for piano and bass, harmonizing strings,
and brushed percussion. The strings can answer in gaps while the piano
develops the harmony around even a simple melody. The prompt asks Jam to
echo the harmonic feel of familiar phrases. Jam generates the backing from
the prompt and live notes, so song recognition and exact tempo matching
are not guaranteed. You can edit the prompt in the Jam window. Space silences
both parts. If Jam closes during a session, you can keep playing the local melody.

Try alternating **G–E**, **A–E**, **B–E**, and **D–E** in C major mode.
Your melody carries the riff, and Jam improvises around it. Run
`bash run-sticks.command --tilt` for the local backing pattern.

## Magenta Jam — hands and legs, sticks only

```sh
bash run-sticks.command
```

This version connects four IMUs to Magenta MRT2 Jam:

| Device | Placement | Input |
| --- | --- | --- |
| 00-R | Right wrist | Kalman-filtered movement selects melody notes |
| 00-L | Left wrist | Kalman-filtered sweep selects the next chord |
| 01-L | Left lower leg | Root bass accents and left-leg twist |
| 01-R | Right lower leg | Fifth bass accents and right-leg twist |

## Physical setup

1. Strap 00-L/R to your wrists and 01-L/R to your lower legs. Keep the sensors
   snug so they follow your limbs.
2. Wait for Magenta to load and stand comfortably still for about a second.
   Each sensor calibrates and enables automatically. Press **C** after moving
   any of the straps to recalibrate in your new resting pose.
3. Take a few alternating steps. **STEP ACCENT** lights up as each leg adds
   its bass note to the harmony. Stronger footwork raises the level.
4. Pivot or twist both legs in one short movement. The dashboard shows how
   far each leg has twisted and displays the new Magenta preset.

The style changes once when the gyros measure about **30° of rotation around
vertical on each leg within about ¾ of a second**. Twist in the same direction
or mirror the legs inward/outward. You can lead with either leg. Let both legs
settle briefly before twisting again. The 1.2-second cooldown prevents one
twist and its rebound from cycling through presets.

Either leg can add bass accents independently. The step detector uses leg swing
and linear motion, with thresholds based on noise measured during calibration.
The rhythm follows the timing of your steps. Coordinated turning while stepping
also advances the harmony every **90°** through C → Am → F → G. Right-wrist motion selects melody independently of this leg progression.
After selecting a chord with left-wrist motion, that manual chord takes precedence
over the four-chord leg progression.

## Kalman-filtered wrist instruments — no buttons

**00-L selects chords; 00-R plays melody notes.** The physical wrist buttons
have no musical effect. Firmware power controls remain available.

1. Hold both sticks still in a comfortable pose for about **one second**.
   The app measures gyro bias and sensor noise, initializes the Kalman filters,
   and shows **KALMAN READY / SILENT**. Press **C** to recalibrate both wrists
   and legs, or select **1 / 2** and press **R** to recalibrate one wrist.
2. **Right / 00-R:** move gently for lower melody notes; use stronger sweeps
   or accents for higher notes. Filtered linear acceleration and angular speed
   select stable motion bands. The available notes are **C4 D4 E4 F4 G4 A4 B4
   C5 D5 E5**, including the native piano's **L / ;** notes. A short band dwell
   and hysteresis reduce chatter. Stillness releases the note.
3. **Left / 00-L:** make a deliberate sweep, turn or acceleration burst to
   choose and hear the next chord. Settle until **Kalman READY** appears before
   another gesture. Keep moving to sustain the selected chord; settling
   releases it. A continuous gesture/rebound advances only once. A
   0.8-second cooldown prevents accidental rapid cycling.
4. Use both hands together: the right melody plays over the selected left chord.
   When both wrists settle, their sound releases. Static poses and table noise
   do not maintain notes. No height, distance or absolute position is estimated.

The fourteen chord choices are:

**C → Dm → Em → F → G → Am → Bdim → Cmaj7 → Dm7 → Em7 → Fmaj7 → G7 → Am7 → Bm7b5 → repeat.**

The chord is retained between gestures. A selection previews briefly, and
00-L continues sounding that chord for as long as filtered left-hand motion
continues. Its sound is not limited to the preview timer. Settling releases
the left chord; it also accompanies right-hand notes and footwork. Manual wrist selection takes precedence over the original four-chord
leg progression. Before the first manual selection, that progression is still
available. The original leg rotation/step detection, preset changes and bass
timing are unchanged; bass uses the selected chord's root and fifth.

### Filtering and stability

Only the two wrist streams use the new filter pipeline. Each of their six axes
has a two-state **value/rate Kalman filter** with an elapsed-time prediction,
process covariance, measurement variance and Kalman-gain update. Measurement
variance and motion thresholds are estimated during stationary calibration.
Filtered gyro rotates the gravity reference; filtered acceleration supplies
motion with gravity removed. A separate raw-data rest check releases sound
and resets residual filter motion after settling. Filters do not infer position.

Activation needs about 60 ms of filtered movement supported by fresh raw data;
stationary readings hard-release the gate after roughly 250–400 ms. The melody
has an 80 ms band dwell. These are controller timings, not measured physical
sensor-to-audio latency. Kalman filtering reduces noise; it cannot guarantee
accurate absolute position or remove Magenta's generation latency.

Gaps over 120 ms, invalid input and reconnection require a fresh stationary
calibration. Pause silences immediately and requires settling before motion can
sound again. The dashboard shows the filtered wrist acceleration/gyro readings,
the selected note/chord, and READY / SETTLE states. Magenta receives the notes
as guidance and may embellish their sound or timing.

## Controls and checks

C calibrates all four worn sensors; R resets the selected device. Keys 1–4
select a device. Space pauses or resumes and Esc silences. W reconnects
all devices. Disconnected subscriptions retry automatically. Comma/period
still navigate styles manually. Click **Test Magenta sound** or press **T**
to check audio while the controller is enabled. The dashboard shows when
Magenta produces a signal. Check the selected output in macOS Sound settings
if the dashboard shows a signal and you hear nothing.

```sh
bash run-sticks.command --demo       # Explicit simulation
.venv/bin/python -m unittest discover -s tests -q
# Close the performance before checking the native app separately:
.four-watch-venv/bin/python tools/check_jam.py
```

The native smoke test verifies actual preset navigation, melody/harmony MIDI
input, generated audio signal and pause, using simulated sensor streams.
Floor-centre tracking is not tested or claimed because it is not implemented.
Logs: `~/Library/Logs/motion-to-music/sticks-launch.log`.

## Optional direct sound experiment

The direct synthesis experiment below is available explicitly with
`bash run-sticks.command --direct`. It does not connect to Magenta.


Two M5StickC Plus2 sensors directly drive a local electronic instrument.
There is **no generated backing track, automatic melody, or timed sequencer**
in this optional instrument. Both sensors have the same role. Neither wrist angle nor
left/right direction selects a note.

```sh
bash run-sticks.command --direct
```

The direct experiment opens a separate instrument. Hold both sensors still for
about half a second so each measures its gyro bias, then move naturally.
Names: `M5StickC-IMU-00-L` and `M5StickC-IMU-00-R`.

## What your movement creates

- Motion energy excites a bank of consonant electronic tones. Your movement
  timing creates the swells and accents; there is no background beat.
- Faster linear/rotational movement moves the blend through a higher register.
- More abrupt movement broadens the blend and adds harmonic brightness.
- Stillness releases the sound. A held pose does not keep music playing.

These controls change the waveform and spectral content, not only volume.
Sensor contributions are combined symmetrically; swapping the devices does
not change their musical functions. One sensor works independently with a
smaller contribution. The instrument is an evolving tonal texture, not a
complete song generator or an interpretation of choreography.

The system uses acceleration plus gyro for gravity compensation and motion
energy. It does not estimate absolute hand position or recognize dance steps.
Its movement-abruptness estimate is a heuristic, not a score of dance quality.
Research on [fluid movement sonification](https://link.springer.com/article/10.1007/s12193-018-0278-y)
informed the continuous interaction; the particular synthesis and thresholds
here are a prototype requiring listening and dance testing.

## Sound and controls

The dashboard names the actual audio output and shows the signal peak.
On this Mac the last checked default output was **External Headphones**.
Listen there, or select the desired Mac output before launching. T plays a
short diagnostic tone independent of sensor input. Esc cancels it.

| Key | Action |
| --- | --- |
| Space | Pause / enable movement response |
| Esc | Silence and pause |
| C | Reset both sensors; settle briefly afterward |
| W | Reconnect sensors |
| T | Short test sound |

The audio callback runs at 48 kHz in 256-sample blocks. Per-sample smoothing
avoids abrupt control changes. This is buffer configuration, not a measured
end-to-end latency claim: BLE, filtering, the OS and audio hardware add delay.
Controls older than 200 ms fade out even if the UI stops updating. Sensor
sample gaps over 120 ms remove their direct sound contribution and require
fresh calibration. Pause/disconnect never starts simulated movement.

```sh
bash run-sticks.command --direct --demo                 # Explicit simulation
bash run-sticks.command --direct --list-audio
bash run-sticks.command --direct --audio-device 'External Headphones'
.venv/bin/python -m unittest discover -s tests -q
```

The launcher uses `.venv` and installs `requirements-sticks.txt` if necessary.
No MRT2 model, Metal build or generative app is needed for direct mode.
Logs: `~/Library/Logs/motion-to-music/sticks-launch.log`.

Tests inspect actual rendered PCM: silence without movement, response within
50 ms to a supplied sound-control change, spectrum changes, bounded output,
repeatability, sensor-swap symmetry, dropout and the rendered demo dashboard.
The 50 ms test covers synthesis response only, not physical sensor latency.

## Optional earlier modes

The previous Jam experiment remains available explicitly:

```sh
.four-watch-venv/bin/python tools/launch_sticks.py
```

That mode uses an AI-generated backing texture controlled by movement; it is
the default performance engine. The original watch utilities remain in
`motion_music.legacy` and Git history. The old launcher shortcuts now open
Direct Movement.

Existing stick firmware already sends the required six-axis readings; no
reflashing is needed. See [firmware setup](firmware/README.md). The Desktop
`ropeflow_broadcaster-2.ino` remains unchanged.
