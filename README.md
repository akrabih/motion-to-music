# Motion to Music — hands and legs, sticks only

```sh
bash run-sticks.command
```

This version connects four IMUs to Magenta MRT2 Jam:

| Device | Placement | Input |
| --- | --- | --- |
| 00-L, 00-R | Wrists | Melody phrases and a chord gesture on either wrist |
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
also advances the harmony every **90°** through C → Am → F → G. A wrist tilt
and hold can advance that same progression.

## Wrist phrases

Tilt either hand about **55°** from its starting pose and hold for about
**0.3 seconds** to play the next chord. Return the hand to its starting pose
to use the gesture again. Both hands use the same C → Am → F → G progression
as turning steps. The melody follows the selected chord.

Both hands use the same movement-quality detector, with separate phrase
voices so different simultaneous movements can both contribute:

| Detected movement | Musical response |
| --- | --- |
| Flowing sweep | Connected, longer chord-tone phrases |
| Sharp accent | Short note in a higher register |
| Repeated pulses | Rhythmic motif advancing on detected movement peaks |
| Circular movement | A different contour advancing with the observed arc |
| Rest | Release the melody |

These are untrained heuristics, not a dance-genre classifier. Pulses need at
least three regular peaks; circular movement needs sustained planar direction
changes. The dashboard shows each hand's classification. Physical placement
and overlapping gestures affect the result; a live dance test is necessary.
Magenta receives step accents, melody and chord notes as guidance and may
embellish their sound or timing. Use the dashboard to compare gesture detection
with what you hear when trying the mapping on your body.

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
