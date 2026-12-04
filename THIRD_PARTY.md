# Third-party notices

The launcher builds an isolated local checkout of [Magenta RealTime](https://github.com/magenta/magenta-realtime/tree/694a545e4ba0b88bf1150137b129582166d3e07f) under Apache License 2.0. The checkout retains the upstream copyright and license notices. `tools/prepare_mrt2.py` applies the Jam integration patches, and `native/MotionWatchBridge.*` supplies the local control bridge. The upstream source is downloaded during setup.

Live camera mode downloads the [MediaPipe Pose Landmarker Lite model](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker#models) for local inference. Magenta shared resources and model weights are obtained separately from the upstream project. Models and Python dependencies carry their respective upstream terms.
