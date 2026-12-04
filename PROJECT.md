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

OpenCV captures the camera feed. MediaPipe Pose Landmarker extracts image and world landmarks for one dancer on-device. The camera worker shares the latest frame with the performance loop. Visibility checks drop occluded landmarks, and the controller expires poses after 220 ms. Scaling joint motion by torso length makes the controls less sensitive to the dancer's distance from the camera.

## Motion mapping

| Input | Implementation |
| --- | --- |
| Motion intensity and abruptness | The controller combines normalized joint velocities across the arms, torso, and legs. Smoothed speed drives level, and changes in velocity affect local tone and Magenta's generation parameters. |
| Body shape | Wrist and ankle spread relative to the torso is smoothed and mapped to discrete melody and harmony bands. A boundary margin and dwell time reduce rapid switching. |
| Footfalls | Ankle, heel, and toe landmarks track a lift and landing. Nearby detections form one bass accent. Stance width chooses the bass register, and descent speed sets the note velocity. The preview marks the landing with a ring. |
| Style turns | Shoulder and hip angles from MediaPipe's world landmarks must turn together. The gesture rearms after the dancer faces forward again. |
| Guided practice | Opening starts the backing, rising and sweeping advances the chord, twisting changes style, and gathering stops the backing. The next cue appears when the current move is detected. |

The local synthesizer plays melody notes and bass attacks. The performance loop sends note guidance, volume, and preset changes to a native Objective-C++ bridge in Magenta Jam over localhost UDP. The bridge acknowledges control snapshots and releases held notes if the control stream stops. The local synth ties bass attacks to the dancer's step timing while the generated backing follows the musical guidance.

## Implementation and verification

| Location | Responsibility |
| --- | --- |
| [`vision.py`](motion_music/camera/vision.py) | Webcam capture and MediaPipe inference |
| [`flow.py`](motion_music/camera/flow.py) and [`body.py`](motion_music/camera/body.py) | Continuous dance mapping, footfall detection, and guided gesture recognition |
| [`jam.py`](motion_music/camera/jam.py) and [`body_view.py`](motion_music/camera/body_view.py) | Performance loop, keyboard controls, preview, and cue rendering |
| [`synth.py`](motion_music/synth.py) | Local audio rendering |
| [`jam_bridge.py`](motion_music/jam_bridge.py) and [`MotionJamBridge.mm`](native/MotionJamBridge.mm) | Control snapshots between the Python app and native Magenta Jam |
| [`tools/`](tools/) and [`tests/`](tests/) | Build setup, native smoke check, and automated tests |

The automated suite uses simulated poses to check footfall timing and feedback, contributions from different body regions, guided practice, style changes, gesture rearming, and release on pause or tracking loss. It also tests the launcher, loopback transport, and local audio samples. The native smoke check runs on an Apple Silicon Mac with the model assets installed.

The webcam instrument is designed for a single dancer in frame. Occluded feet and incomplete poses can reduce footfall detection. The mappings use heuristics tuned for the performance prototype. End-to-end motion-to-audio latency has yet to be measured.

The final choreography implementation was developed at [`a41c76b`](https://github.com/akrabih/motion-to-music/commit/a41c76b46f13bb50218f6b758d1b0abfc33c40fb). See the contributor history and [third-party notices](THIRD_PARTY.md) for attribution.
