# Motion to Music

Motion to Music turns full-body dance into a live musical performance. MediaPipe tracks one dancer through a webcam, footfalls play bass notes and light up the preview, and the dancer's motion guides a backing track generated locally by Magenta RealTime 2.

**[Watch the project demo](media/motion-to-music-demo.mp4)** (1 min 18 sec, MP4)

| Movement | Musical response |
| --- | --- |
| Move more or settle into stillness | Raise the intensity of the music or let it fade |
| Move smoothly or change direction sharply | Shape the phrasing, variation, and local tone |
| Open or close your body shape | Move through melody registers and change the harmony |
| Tap or step with either foot | Play a bass accent and mark the landing in the preview |
| Turn your shoulders and hips together | Advance the Magenta style. Face forward to rearm the gesture. |

## Run on macOS

You need an Apple Silicon Mac running macOS 14 or later, native ARM64 Python 3.12, Git, and Xcode with the Metal toolchain. A built-in or USB webcam is the only motion input. Allow camera access when macOS prompts. The first launch needs internet access to install dependencies, download the pose model, and build the native Jam app.

Use the [Magenta model setup guide](https://github.com/magenta/magenta-realtime/blob/main/docs/models.md) to download the shared resources and an MLX streaming model. The small model is a good starting point. The launcher looks for an exported `.mlxfn` file next to its matching `_state.safetensors` file and for shared resources under `~/Documents/Magenta/magenta-rt-v2/`. Set `MOTION_MODEL` and `MOTION_RESOURCES` if your files live elsewhere.

```sh
git clone https://github.com/akrabih/motion-to-music.git
cd motion-to-music
bash run-camera.command
```

Step back until your head and feet fit in the preview. Dance freely. Press **Space** to pause or resume, **,** or **.** to change styles, and **Esc** to quit.

| Option | What it does |
| --- | --- |
| `--demo` | Plays a simulated dance sequence using the same musical controls. Requires Mac audio and the Magenta assets. |
| `--practice` | Guides you through opening, rising, twisting, and gathering to control the backing, harmony, and style. |
| `--camera-index 1` | Selects another webcam. |
| `--check` | Checks the SDK, model assets, and Node/npm without building the app. |

## How it works

OpenCV captures the webcam frames and MediaPipe extracts pose landmarks on the Mac. The dance controller measures joint movement, body shape, and foot landings. The local synth plays the immediate melody and bass cues, while the controller sends note, volume, and style changes to Magenta Jam over localhost. The [technical report](PROJECT.md) explains each mapping and links to its implementation.

## Verify the project

On macOS, after the launcher creates the Python environment:

```sh
.camera-venv/bin/python -m unittest discover -s tests -v
```

The unit tests use simulated inputs and require no webcam or Magenta weights. After a successful native build, close the performance and run `.camera-venv/bin/python tools/check_jam.py` to check the live Jam bridge and generated audio.

See [third-party notices](THIRD_PARTY.md) for upstream code, models, and dependencies.
