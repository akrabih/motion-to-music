# Motion to Music technical report

The project explores how a dancer can shape live music through whole-body movement. The instrument combines smooth controls, such as motion intensity and body openness, with discrete events, such as a foot landing or a coordinated turn. A dancer can improvise freely or use the guided practice phrase to learn individual cues.

## Signal path

```mermaid
flowchart LR
    A[Webcam] --> B[MediaPipe pose landmarks]
    B --> C[Dance controller]
    C --> D[Local synth]
    C --> E[Motion Jam]
    C --> F[Footfall feedback]
    D --> G[Audio output]
    E --> G
```

OpenCV captures the camera feed. MediaPipe Pose Landmarker extracts one dancer's image and world landmarks on-device. The camera worker shares the latest frame with the performance loop. The controller uses timestamps, visibility checks, and body-relative measurements to smooth its control signals and discard stale poses. Camera capture, pose inference, and audio rendering have separate execution paths.

The controller combines movement from the arms, torso, and legs. Body shape shifts melody and harmony through stable bands, while movement intensity and abruptness affect level and tone. The footfall detector follows the rise and landing of each foot, scores the accent, and uses stance width to choose a bass register. A brief ring in the preview shows which foot triggered the note. Style turns rearm after the dancer faces forward. An optional pair of leg IMUs supplies a fallback when pose-based turn tracking is unavailable.

The local synthesizer plays note changes and bass attacks. The performance loop sends note guidance, volume, and preset changes to an Objective-C++ bridge in Magenta Jam over localhost UDP. The local synth ties bass attacks to the dancer's step timing while the generated backing follows the musical guidance.

## Implementation and verification

| Location | Responsibility |
| --- | --- |
| `motion_music/camera/` | Pose capture, continuous dance mapping, guided practice, and preview feedback |
| `motion_music/synth.py` | Local audio rendering |
| `motion_music/sticks/` and `motion_music/imu.py` | Jam transport, leg motion processing, and optional BLE input |
| `native/` and `tools/` | Native Jam integration, build setup, and smoke checks |
| `tests/` | Simulated motion, receiver fixtures, transport, setup, and rendered audio |

The automated suite checks footfall timing and feedback, independent contributions from body regions, style changes, gesture rearming, and release on pause or tracking loss. Guided practice and the optional leg path are exercised with simulated inputs. The native smoke check runs on an Apple Silicon Mac with the model assets installed.

The webcam instrument is designed for a single dancer in frame. Occluded feet and incomplete poses can reduce footfall detection. The mappings use heuristics tuned for the performance prototype. End-to-end motion-to-audio latency has yet to be measured.

The final choreography implementation was developed at [`a41c76b`](https://github.com/akrabih/motion-to-music/commit/a41c76b46f13bb50218f6b758d1b0abfc33c40fb). See the contributor history and [third-party notices](THIRD_PARTY.md) for attribution.
