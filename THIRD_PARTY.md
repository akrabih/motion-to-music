# Third-party sources

The four-watch launcher downloads and builds Google's
[Magenta RealTime](https://github.com/magenta/magenta-realtime) at commit
`694a545e4ba0b88bf1150137b129582166d3e07f` under its Apache License 2.0.
The downloaded checkout retains its upstream copyright and license notices.
`tools/prepare_mrt2.py` applies the documented local modifications to a separate
Jam build. `native/MotionWatchBridge.*` supplies the local four-watch control
adapter. The original upstream files are not vendored into this repository.

Model weights and dependencies retain their respective upstream licenses.
No model weights are redistributed by motion-to-music. Existing BLE/Pygame
Python dependencies retain their respective licenses.
