# Optional leg sensors

Two M5StickC Plus2 devices can supplement the camera's style-turn detection. Attach one securely to each lower leg and stand still briefly at launch so the software can calibrate the gyros. Press **W** in the performance window to reconnect the sensors.

In Arduino, install the ESP32 board support and M5Unified library, select **M5StickC Plus2**, and open [the broadcaster sketch](imu_broadcaster/imu_broadcaster.ino). Set the sketch's `IMU_PAIR_ID` default to `"01"`. Build separately for each device with `IMU_ROLE_LOCK_L` or `IMU_ROLE_LOCK_R`, respectively. If building without extra compiler flags, the sketch defaults to left. Change its fallback `IMU_ROLE_LOCK` to `'R'` before uploading the right build.

The receiver expects `M5StickC-IMU-01-L` and `M5StickC-IMU-01-R`. After setup, close the performance and inspect each device stream.

```sh
.camera-venv/bin/python -m motion_music.imu --name M5StickC-IMU-01-L --duration 10
.camera-venv/bin/python -m motion_music.imu --name M5StickC-IMU-01-R --duration 10
```

The sketch sends acceleration in g and gyro in degrees per second at approximately 55 Hz. Its 36-byte little-endian `<6fQ4B>` packet contains six sensor readings, a millisecond timestamp, protocol version, role, buttons, and battery. The receiver uses a monotonic clock for packet arrival timing.
