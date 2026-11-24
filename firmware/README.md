# M5StickC Plus2 hand firmware

The repository sketch is adapted from the existing Desktop
`ropeflow_broadcaster-2.ino`. It preserves the M5 display, connection sounds,
A/B events, pair naming and compile-time role flags, and removes the watch backend.
The Desktop original is unchanged.

Use `imu_broadcaster/imu_broadcaster.ino` with the Arduino ESP32 board support
and **M5Unified** library. Select the **M5StickC Plus2** board. This sketch no
longer supports T-Watch boards.

Build and flash the two devices separately:

- Left stick: default build, or pass `-DIMU_ROLE_LOCK_L`.
- Right stick: pass `-DIMU_ROLE_LOCK_R` (or set the default `IMU_ROLE_LOCK` to `'R'`).

The default is **left**. Flashing the unchanged default twice creates duplicate
names. Role is fixed in the binary: buttons cannot change it during play.
Names are `M5StickC-IMU-00-L` and `M5StickC-IMU-00-R`.

The sketch sends acceleration in g and gyro in degrees/second at about 55 Hz.
It uses M5Unified for the IMU, display and Plus2 power control. Hold A+B for
1.2 seconds to shut down. The Plus2's hardware power-button behavior still
applies. A/B state is transmitted but does not trigger music in this mode.

Packet: little-endian `<6fQ4B>` (36 bytes), consisting of ax/ay/az,
gx/gy/gz, timestamp milliseconds, version=2, role=0/1, buttons, battery.
Button bits: A held=1, B held=2, A pressed=8, B pressed=16.
Battery 255 means unknown. Receiver writes epoch milliseconds to the clock
characteristic; sensor deltas and gaps on the Mac use monotonic arrival time.

After flashing, close other receivers and inspect each stream:

```sh
.venv/bin/python helo.py --name M5StickC-IMU-00-L --duration 10
.venv/bin/python helo.py --name M5StickC-IMU-00-R --duration 10
```

Rotate the stick and check that gyro values change, then hold still and check
that they return near zero. Confirm the displayed role matches its hand.
Firmware must be compiled and tested on the physical Plus2 before performance;
the Python test suite does not compile or flash it.

## Live compatibility check — 20 November 2026

Both existing sticks connected simultaneously with their current firmware:

| Device | Packets over ~4 seconds | Role | Gyro observation |
| --- | --- | --- | --- |
| 00L | 177 | L (0) | Nonzero readings; maximum axis magnitude 0.67 deg/s during this check |
| 00R | 178 | R (1) | Rotation up to 132.75 deg/s; two melody gesture attacks |

Both completed gyro/pose calibration. This confirms the existing firmware's
wire compatibility and live gyro input; it does not establish dance quality.
Neither device was reflashed. Arduino CLI is present, but its ESP32 platform
and M5Unified libraries are not installed, so the revised repository sketch
has not been compiled locally.
