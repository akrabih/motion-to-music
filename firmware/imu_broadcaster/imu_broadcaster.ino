/*
  SoniqFlow ropeflow IMU broadcaster — v0.2 firmware.

  Forked from Music-Intelligence-Lab/M5StickCPlus2-Bluetooth-Data-Broadcaster
  (commit 5d6c625). v0.1 advertised ID 0..3 with body labels (forearm/leg, L/R)
  for dance use. v0.2 collapses to two roles — L and R — for rope flow, frees
  the front button for player-facing actions, and adds button events to the
  BLE packet so the receiver can drive MIDI directly from the device.

  Supported targets from one sketch:
  - M5StickC Plus 1.1 / Plus2 (accelerometer + gyroscope via M5Unified)
    [primary; M5Unified abstracts both Plus revisions transparently —
     pick "M5Stick-C-Plus" for the original 1.1, "M5StickC-Plus2" for v2]
  - LilyGo/TTGO T-WATCH-2020 (BMA423 accelerometer, gyro fields sent as 0)
    [touchscreen A/B controls; side-button short press sends an A edge]

  Build target auto-selection:
  - Any M5Stick-C-Plus / Plus2 board -> M5 backend
  - T-WATCH board (e.g. TWATCH_2020_V3) -> T-WATCH backend

  Optional manual override:
  - Add compiler define IMU_FORCE_M5=1
  - Add compiler define IMU_FORCE_TWATCH=1

  Role assignment (both paths):
  - Default build: role is compile-time locked via the IMU_ROLE_LOCK macro
    near the top of this file. Set to 'L' for one stick, 'R' for the other,
    flash each device once. NVS and BtnA-at-boot cannot change the role at
    runtime. This prevents the "both sticks named -R" failure mode.
  - Legacy build (IMU_ROLE_LOCK undefined): role is loaded from NVS and
    toggled by holding BtnA at boot.

  Button events:
  - BtnA and BtnB held/edge state is encoded in the BLE packet's
    button_flags byte. The firmware does not consume button presses during
    play — the receiver decides what each button does.
  - T-WATCH: bottom touchscreen A/B controls send the same held/edge bits.
    The PMU side button sends an A edge on a short press (no held state).
    Hold the touchscreen OFF control for 1.2 s, or long-press the side
    button, to shut down. Neither button changes the locked role.

  BLE packet v2 (36 bytes):
    float ax, ay, az;        // 12B
    float gx, gy, gz;        // 12B
    uint64_t t_ms;           //  8B  epoch ms
    uint8_t  version;        //  1B  = 2
    uint8_t  role;           //  1B  0 = L, 1 = R
    uint8_t  button_flags;   //  1B  see below
    uint8_t  battery_pct;    //  1B  0..100 = M5.Power.getBatteryLevel(),
                             //         0xFF = unknown / no power IC.
                             //       Pre-battery v2 firmware sent this byte
                             //       as 0; the receiver treats 0 as "unknown"
                             //       too, so an old stick stays compatible
                             //       and just displays bat: — until reflashed.

  button_flags layout:
    bit 0 : BtnA held (current state, 1 = pressed)
    bit 1 : BtnB held
    bit 2 : reserved
    bit 3 : BtnA pressed-edge since last packet (sticky, cleared on send)
    bit 4 : BtnB pressed-edge
    bit 5 : reserved
    bits 6..7 : reserved

  v0.1 receivers that read 32 bytes still parse the IMU + timestamp fields
  unchanged; they ignore the extra 4 bytes. v0.2 receivers branch on
  packet length to decode role and button_flags.
*/

#include <Preferences.h>

#include <BLEAdvertising.h>
#include <BLE2902.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>

#include <esp_timer.h>

#include <cstring>
#include <string>

#if defined(IMU_FORCE_M5) && defined(IMU_FORCE_TWATCH)
#error "Define only one override: IMU_FORCE_M5 or IMU_FORCE_TWATCH."
#endif

#if defined(ARDUINO_T_WATCH_S3) || defined(ARDUINO_T_WATCH_S3_ULTRA)
#error "This sketch supports T-WATCH-2020 V1/V2/V3, not T-WATCH-S3."
#endif

#if defined(IMU_FORCE_TWATCH) || \
    defined(LILYGO_WATCH_2020_V1) || \
    defined(LILYGO_WATCH_2020_V2) || \
    defined(LILYGO_WATCH_2020_V3) || \
    defined(ARDUINO_TWATCH_BASE) || \
    defined(ARDUINO_TWATCH_2020_V1) || \
    defined(ARDUINO_TWATCH_2020_V2) || \
    defined(ARDUINO_TWATCH_2020_V3) || \
    defined(ARDUINO_TWATCH) || \
    defined(ARDUINO_TWatch)
#define IMU_BOARD_TWATCH 1
#else
#define IMU_BOARD_TWATCH 0
#endif

#if defined(IMU_FORCE_M5)
#undef IMU_BOARD_TWATCH
#define IMU_BOARD_TWATCH 0
#endif

#if IMU_BOARD_TWATCH
#define IMU_BOARD_M5 0
#else
#define IMU_BOARD_M5 1
#endif

#if IMU_BOARD_M5
// M5Unified.h transitively pulls in M5GFX (provides M5Canvas etc.), so a
// separate M5GFX library install is not required. Older Arduino IDE setups
// that pinned an early M5Unified version may need M5GFX installed too;
// re-add `#include <M5GFX.h>` here in that case.
#include <M5Unified.h>
#else
#include <esp_arduino_version.h>
#if ESP_ARDUINO_VERSION_MAJOR >= 3
#error "T-WATCH-2020 requires esp32 by Espressif Systems 2.0.17 in Boards Manager; TTGO_TWatch_Library uses removed ESP32 3.x LEDC APIs."
#endif
#include <Wire.h>
#include <driver/i2s.h>
#include <cmath>

// TTGO_TWatch_Library requires a watch model define before LilyGoWatch.h.
#if defined(ARDUINO_TWATCH_2020_V1) && !defined(LILYGO_WATCH_2020_V1)
#define LILYGO_WATCH_2020_V1
#endif
#if defined(ARDUINO_TWATCH_2020_V2) && !defined(LILYGO_WATCH_2020_V2)
#define LILYGO_WATCH_2020_V2
#endif
#if defined(ARDUINO_TWATCH_2020_V3) && !defined(LILYGO_WATCH_2020_V3)
#define LILYGO_WATCH_2020_V3
#endif
// Some esp32 core/board package versions expose only generic T-WATCH macros.
// If no explicit model was selected, default to 2020 V3 (the target used by this sketch).
#if !defined(LILYGO_WATCH_2020_V1) && !defined(LILYGO_WATCH_2020_V2) && !defined(LILYGO_WATCH_2020_V3)
#define LILYGO_WATCH_2020_V3
#endif
#if (defined(LILYGO_WATCH_2020_V1) + defined(LILYGO_WATCH_2020_V2) + defined(LILYGO_WATCH_2020_V3)) != 1
#error "Select exactly one T-WATCH-2020 revision, matching the hardware."
#endif

// NOTE: keep this as a direct include so Arduino's library resolver picks it up.
#if defined(IMU_TWATCH_USE_TTGO_H)
#include <TTGO.h>
#else
#include <LilyGoWatch.h>
#endif
#endif

#ifndef TFT_BLACK
#define TFT_BLACK 0x0000
#endif
#ifndef TFT_WHITE
#define TFT_WHITE 0xFFFF
#endif

// ======================= BLE UUIDs (match receiver) =======================
static constexpr const char* kServiceUUID  = "12345678-1234-5678-1234-56789abcdef0";
static constexpr const char* kImuCharUUID  = "12345678-1234-5678-1234-56789abcdef1";
static constexpr const char* kTimeCharUUID = "12345678-1234-5678-1234-56789abcdef2";

// ======================= Tuning =======================
static constexpr uint8_t kRoleL = 0;
static constexpr uint8_t kRoleR = 1;
static constexpr uint8_t kMaxRole = 1;          // L (0) or R (1)
static constexpr uint8_t kPacketVersion = 2;
static constexpr uint32_t kImuPeriodMs = 18;    // ~55 Hz
static constexpr uint32_t kUiPeriodMs = 250;    // UI refresh
// ======================= Role lock (compile-time) =======================
// One stick = one role, baked into the binary. The role is decided by
// compile-time flag, in this priority order:
//   1. -DIMU_ROLE_LOCK_R (build flag) -> R
//   2. -DIMU_ROLE_LOCK_L (build flag) -> L
//   3. no build flag -> the default below (currently L)
//   4. all three undefined -> fall back to legacy NVS + BtnA-at-boot toggle
//
// In practice the build flag is set by scripts/flash_m5.py, which looks up
// each connected stick's MAC in firmware/role_map.json and passes the right
// -D to arduino-cli. Editing this file by hand is no longer needed.
#if defined(IMU_ROLE_LOCK_R)
  #define IMU_ROLE_LOCK 'R'
#elif defined(IMU_ROLE_LOCK_L)
  #define IMU_ROLE_LOCK 'L'
#else
  #define IMU_ROLE_LOCK 'L'   // default when flashed without a build flag
#endif

#ifdef IMU_ROLE_LOCK
static_assert(IMU_ROLE_LOCK == 'L' || IMU_ROLE_LOCK == 'R',
              "IMU_ROLE_LOCK must be 'L' or 'R'.");
static constexpr uint8_t kLockedRole = (IMU_ROLE_LOCK == 'L') ? kRoleL : kRoleR;
#endif

// ======================= Pair ID (compile-time string) =======================
// Two-digit zero-padded pair label baked into the BLE device name so the
// receiver can distinguish pairs of sticks (Pair 01 vs Pair 02 etc.) when
// more than one pair is powered on. Set via -DIMU_PAIR_ID=\"02\" by
// scripts/flash_m5.py, sourced from firmware/role_map.json. When the macro
// isn't supplied at all we fall through to "00", which the Python receiver
// treats as the legacy / unspecified pair.
#ifndef IMU_PAIR_ID
#define IMU_PAIR_ID "00"
#endif

// button_flags bit layout (also documented in the file header)
static constexpr uint8_t kBtnA_Held = 0x01;
static constexpr uint8_t kBtnB_Held = 0x02;
static constexpr uint8_t kBtnA_Edge = 0x08;
static constexpr uint8_t kBtnB_Edge = 0x10;

#if IMU_BOARD_TWATCH
// This is the PMU interrupt output, not a physical button held-state pin.
static constexpr int kTwatchButtonPin = AXP202_INT;
static constexpr float kTwatchAccelToG = 8.0f / 2048.0f;  // 12-bit, +/-8 g
static constexpr int16_t kTwatchControlsY = 200;
#endif

// ======================= Persisted settings =======================
Preferences prefs;
uint8_t gRole = kRoleL;     // 0 = L, 1 = R
String gDeviceName;

// ======================= Button state =======================
// Updated each loop iteration by the board-specific button capture path.
// gButtonPressedEdge is sticky: bits set on rising edge stay set until the
// next BLE packet is sent (see consumeButtonEdges).
volatile uint8_t gButtonHeld = 0;
volatile uint8_t gButtonPressedEdge = 0;

// ======================= BLE globals =======================
BLEServer* gServer = nullptr;
BLEService* gService = nullptr;
BLECharacteristic* gImuChar = nullptr;
BLECharacteristic* gTimeChar = nullptr;
BLEAdvertising* gAdvertising = nullptr;

bool gConnected = false;
bool gOldConnected = false;

// ======================= Time sync (epoch_ms = uptime_ms + offset_ms) =======================
volatile int64_t gEpochOffsetMs = 0;
volatile bool gTimeSynced = false;

// ======================= Packet (v2: 36 bytes) =======================
#pragma pack(push, 1)
struct ImuPacketV2 {
  float ax, ay, az;
  float gx, gy, gz;
  uint64_t t_ms;
  uint8_t version;        // = kPacketVersion
  uint8_t role;           // 0 = L, 1 = R
  uint8_t button_flags;   // see kBtn* constants
  uint8_t battery_pct;    // 0..100 from M5.Power.getBatteryLevel();
                          // 0xFF when the board doesn't expose a battery
                          // level (e.g. some T-WATCH PMU variants).
};
#pragma pack(pop)
static constexpr uint8_t kBatteryUnknown = 0xFF;

static_assert(sizeof(ImuPacketV2) == 36,
              "ImuPacketV2 must be 36 bytes (6 floats + uint64 + 4 bytes).");

static uint64_t uptimeMs() {
  return static_cast<uint64_t>(esp_timer_get_time() / 1000ULL);
}

static uint64_t deviceTimeMs() {
  int64_t t = static_cast<int64_t>(uptimeMs()) + gEpochOffsetMs;
  if (t < 0) t = 0;
  return static_cast<uint64_t>(t);
}

static String makeDeviceName(uint8_t role) {
  // Receiver scans by substring "M5StickC-IMU". Name layout:
  //   "M5StickC-IMU-<PAIR>-<ROLE>", e.g. "M5StickC-IMU-02-R".
  // PAIR is a two-digit string baked at compile time (IMU_PAIR_ID),
  // defaulting to "00" when no pair flag was supplied. The receiver
  // parses both this format and the older "M5StickC-IMU-L" pair-less
  // names for backward compatibility with sticks flashed before the
  // pair-ID feature landed.
  return String("M5StickC-IMU-") + IMU_PAIR_ID + "-" + (role == kRoleL ? "L" : "R");
}

static const char* roleLabel(uint8_t role) {
  return (role == kRoleL) ? "L" : "R";
}

static const char* boardName() {
#if IMU_BOARD_M5
  return "M5StickC+2";
#else
  return "T-WATCH-2020";
#endif
}

static bool boardHasGyro() {
#if IMU_BOARD_M5
  return true;
#else
  return false;
#endif
}

#define DRAW_UI_COMMON(DISP, BATTERY_PERCENT, BATTERY_KNOWN, CHARGING)            \
  do {                                                                             \
    (DISP).fillScreen(TFT_BLACK);                                                  \
    (DISP).setTextColor(TFT_WHITE, TFT_BLACK);                                     \
                                                                                   \
    (DISP).setTextSize(2);                                                         \
    (DISP).setCursor(0, 0);                                                        \
    (DISP).println(gDeviceName);                                                   \
    (DISP).printf("BOARD: %s\n", boardName());                                     \
    (DISP).printf("ROLE: %s\n", roleLabel(gRole));                                 \
                                                                                   \
    if ((BATTERY_KNOWN)) {                                                         \
      (DISP).printf("BAT: %d%%", (BATTERY_PERCENT));                               \
      if ((CHARGING)) (DISP).print(" (CHG)");                                      \
      (DISP).println();                                                            \
    } else {                                                                       \
      (DISP).println("BAT: N/A");                                                  \
    }                                                                              \
                                                                                   \
    (DISP).printf("BLE: %s\n", gConnected ? "CONNECTED" : "ADVERTISING");          \
    (DISP).printf("TIME: %s\n", gTimeSynced ? "SYNCED" : "UNSYNCED");              \
    (DISP).printf("GYRO: %s\n", boardHasGyro() ? "NATIVE" : "ZEROED");             \
                                                                                   \
    /* Big role letter (L / R) centered. */                                        \
    (DISP).setTextSize(8);                                                         \
    const String roleStr = String(roleLabel(gRole));                               \
    int16_t x = ((DISP).width() - (DISP).textWidth(roleStr)) / 2;                  \
    if (x < 0) x = 0;                                                              \
    (DISP).setCursor(x, 120);                                                      \
    (DISP).print(roleStr);                                                         \
                                                                                   \
    /* Tiny activity row: A / B indicators when held. */                           \
    (DISP).setTextSize(2);                                                         \
    (DISP).setCursor(0, 220);                                                      \
    const uint8_t held = gButtonHeld;                                              \
    (DISP).printf("A:%s B:%s",                                                    \
                  (held & kBtnA_Held) ? "*" : ".",                                 \
                  (held & kBtnB_Held) ? "*" : ".");                                \
  } while (0)

static bool boardBegin();
static void boardUpdate();
static bool boardButtonAHeldAtBoot();   // for role toggle: read BtnA right after boardBegin()
static void boardCaptureButtons();      // updates gButtonHeld + gButtonPressedEdge
#if IMU_BOARD_TWATCH
static bool boardShutdownRequested();
static void boardPowerOff();
static void playBlockingTone(float freq, uint32_t duration_ms);
#endif
static bool boardReadImu(float* ax, float* ay, float* az, float* gx, float* gy, float* gz);
static void boardGetPower(int* batteryPercent, bool* batteryKnown, bool* charging);
static void boardDrawUi(bool force = false);
static void boardPlayBootTone();        // C-E-G ascending — "device on"
static void boardPlayConnectTone();     // short C5 — "client connected"
static void boardPlayDisconnectTone();  // G-E descending — "client gone"
static void boardPlayShutdownTone();    // G-C descending — "device powering off"

#if IMU_BOARD_M5
// M5 path-only buzzer helpers; forward decls are scoped here so the TTGO
// branch doesn't need stubs for them.
static void buzzerInit();
static void playBlockingTone(float freq, uint32_t duration_ms);
#endif

#if IMU_BOARD_M5
M5Canvas gCanvas(&M5.Display);
bool gCanvasReady = false;

static bool boardBegin() {
  auto cfg = M5.config();
  cfg.clear_display = true;
  cfg.internal_spk = true;   // enable buzzer/speaker (Plus 1.1 buzzer or Plus2 speaker)
  M5.begin(cfg);

  M5.Display.setRotation(0);
  M5.Display.setBrightness(255);

  // Buzzer init (M5.Speaker path or direct LEDC fallback — see below).
  buzzerInit();

  // Full-screen sprite for flicker-free updates.
  gCanvas.setColorDepth(16);
  gCanvas.createSprite(M5.Display.width(), M5.Display.height());
  gCanvas.setTextWrap(false);
  gCanvasReady = true;
  return true;
}

static void boardUpdate() {
  M5.update();
}

static bool boardButtonAHeldAtBoot() {
  // Called once after boardBegin() in setup(). M5.update() must run first
  // for BtnA state to be valid.
  M5.update();
  return M5.BtnA.isPressed();
}

static void boardCaptureButtons() {
  // Refresh gButtonHeld with current state, accumulate edge bits in
  // gButtonPressedEdge. Edges are cleared by the BLE send path after the
  // packet is built (see clearButtonEdges).
  uint8_t held = 0;
  if (M5.BtnA.isPressed()) held |= kBtnA_Held;
  if (M5.BtnB.isPressed()) held |= kBtnB_Held;
  gButtonHeld = held;

  if (M5.BtnA.wasPressed()) gButtonPressedEdge |= kBtnA_Edge;
  if (M5.BtnB.wasPressed()) gButtonPressedEdge |= kBtnB_Edge;
}

static bool boardReadImu(float* ax, float* ay, float* az, float* gx, float* gy, float* gz) {
  const bool okA = M5.Imu.getAccel(ax, ay, az);
  const bool okG = M5.Imu.getGyro(gx, gy, gz);
  return okA && okG;
}

static void boardGetPower(int* batteryPercent, bool* batteryKnown, bool* charging) {
  *batteryPercent = M5.Power.getBatteryLevel();
  *batteryKnown = true;
  *charging = (M5.Power.isCharging() != 0);
}

// ===== Buzzer (M5 path) ======================================================
// Two backends, switchable at compile time:
//
//   BUZZER_USE_LEDC = 0  (default)  — use M5.Speaker.tone() (M5Unified path)
//   BUZZER_USE_LEDC = 1             — bypass M5.Speaker and drive the Plus 1.1
//                                     piezo directly via the ESP32 LEDC PWM
//                                     peripheral on GPIO 2.
//
// If the device is silent with the default M5.Speaker path, set
// `#define BUZZER_USE_LEDC 1` (or pass `-DBUZZER_USE_LEDC=1` as a build flag)
// and re-flash. The direct path doesn't require the speaker to be configured
// in M5Unified at all.
#ifndef BUZZER_USE_LEDC
#define BUZZER_USE_LEDC 1
#endif

static constexpr float kFreqC4 = 261.63f;
static constexpr float kFreqE4 = 329.63f;
static constexpr float kFreqG4 = 392.00f;
static constexpr float kFreqC5 = 523.25f;

#if BUZZER_USE_LEDC

// M5StickC Plus 1.1 has its piezo wired to GPIO 2.
static constexpr int kPiezoPin = 2;
static constexpr int kPiezoLedcResolution = 8;
static constexpr int kPiezoLedcDuty = 128;  // 50% duty for square wave

static void buzzerInit() {
#if (defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3)
  // Arduino-ESP32 core v3.x: pin-based API (channels are auto-allocated).
  ledcAttach(kPiezoPin, 1000 /*base hz*/, kPiezoLedcResolution);
#else
  // Arduino-ESP32 core v2.x: explicit channel API.
  ledcSetup(0, 1000, kPiezoLedcResolution);
  ledcAttachPin(kPiezoPin, 0);
#endif
}

static void playBlockingTone(float freq, uint32_t duration_ms) {
#if (defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3)
  ledcWriteTone(kPiezoPin, static_cast<uint32_t>(freq));
  ledcWrite(kPiezoPin, kPiezoLedcDuty);
  delay(duration_ms);
  ledcWriteTone(kPiezoPin, 0);  // silence
#else
  ledcWriteTone(0, static_cast<uint32_t>(freq));
  ledcWrite(0, kPiezoLedcDuty);
  delay(duration_ms);
  ledcWriteTone(0, 0);
#endif
  delay(20);  // small inter-note gap
}

#else  // M5.Speaker backend (default)

static void buzzerInit() {
  // Explicit init in case M5.begin() didn't bring up the speaker on
  // some Plus 1.1 / M5Unified version combinations.
  M5.Speaker.begin();
  M5.Speaker.setVolume(220);
}

static void playBlockingTone(float freq, uint32_t duration_ms) {
  M5.Speaker.tone(freq, duration_ms);
  // Wait for isPlaying() to clear; polling is more reliable than a fixed
  // delay across M5Unified versions.
  const uint32_t deadline = millis() + duration_ms + 50;
  while (M5.Speaker.isPlaying() && millis() < deadline) {
    delay(5);
  }
  delay(20);
}

#endif  // BUZZER_USE_LEDC

static void boardPlayBootTone() {
  // C-E-G ascending: device just powered on.
  playBlockingTone(kFreqC4, 150);
  playBlockingTone(kFreqE4, 150);
  playBlockingTone(kFreqG4, 280);
}

static void boardPlayConnectTone() {
  // Brief high C5: a client just connected.
  playBlockingTone(kFreqC5, 100);
}

static void boardPlayDisconnectTone() {
  // G-E descending: BLE client disconnected. Shorter / less final than the
  // shutdown tone (G-C reserved for power-off).
  playBlockingTone(kFreqG4, 130);
  playBlockingTone(kFreqE4, 220);
}

static void boardPlayShutdownTone() {
  // G-C descending: device is powering off (BtnA+BtnB combo).
  playBlockingTone(kFreqG4, 150);
  playBlockingTone(kFreqC4, 280);
}

static void boardDrawUi(bool force) {
  static uint32_t lastDraw = 0;
  if (!force && (millis() - lastDraw) < kUiPeriodMs) return;
  lastDraw = millis();

  int battery = -1;
  bool batteryKnown = false;
  bool charging = false;
  boardGetPower(&battery, &batteryKnown, &charging);

  if (gCanvasReady) {
    DRAW_UI_COMMON(gCanvas, battery, batteryKnown, charging);
    gCanvas.pushSprite(0, 0);
  } else {
    auto& d = M5.Display;
    d.startWrite();
    DRAW_UI_COMMON(d, battery, batteryKnown, charging);
    d.endWrite();
  }
}
#else
TTGOClass* gWatch = nullptr;
static constexpr float kFreqC4 = 261.63f;
static constexpr float kFreqE4 = 329.63f;
static constexpr float kFreqG4 = 392.00f;
static constexpr float kFreqC5 = 523.25f;


bool gWatchShutdownRequested = false;
bool gWatchAudioReady = false;

static void watchInitAudio() {
#if defined(TWATCH_DAC_IIS_BCK) && defined(TWATCH_DAC_IIS_WS) && defined(TWATCH_DAC_IIS_DOUT)
  // V1/V3 have an I2S speaker. V2 uses these pins for GPS and has no speaker.
  gWatch->enableAudio();
#if defined(LILYGO_WATCH_2020_V1)
  gWatch->enableLDO3();
#endif
  i2s_config_t config{};
  config.mode = static_cast<i2s_mode_t>(I2S_MODE_MASTER | I2S_MODE_TX);
  config.sample_rate = 16000;
  config.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  config.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  config.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  config.dma_buf_count = 4;
  config.dma_buf_len = 256;
  config.tx_desc_auto_clear = true;
  if (i2s_driver_install(I2S_NUM_0, &config, 0, nullptr) != ESP_OK) return;

  i2s_pin_config_t pins{};
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = TWATCH_DAC_IIS_BCK;
  pins.ws_io_num = TWATCH_DAC_IIS_WS;
  pins.data_out_num = TWATCH_DAC_IIS_DOUT;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) {
    i2s_driver_uninstall(I2S_NUM_0);
    return;
  }
  i2s_zero_dma_buffer(I2S_NUM_0);
  gWatchAudioReady = true;
#endif
}

static bool boardBegin() {
  gWatch = TTGOClass::getWatch();
  if (!gWatch) return false;

  gWatch->begin();
  gWatch->openBL();
  gWatch->setBrightness(255);
  if (!gWatch->tft || !gWatch->bma || !gWatch->power) return false;
  gWatch->tft->setRotation(0);
  gWatch->tft->setTextWrap(false);
  gWatch->tft->fillScreen(TFT_BLACK);

  // getAccel() returns signed 12-bit counts, not milli-g. Set +/-8 g to
  // match M5Unified's MPU6886 range: 2048 / 8 = 256 counts per g.
  if (!gWatch->bma->begin()) return false;
  Acfg config{};
  config.odr = BMA4_OUTPUT_DATA_RATE_200HZ;
  config.range = BMA4_ACCEL_RANGE_8G;
  config.bandwidth = BMA4_ACCEL_NORMAL_AVG4;
  config.perf_mode = BMA4_CONTINUOUS_MODE;
  if (!gWatch->bma->accelConfig(config) || !gWatch->bma->enableAccel()) return false;

  // GPIO35 has no internal pull-up; the board pulls the PMU IRQ line up.
  // Enable PEK events explicitly, then discard stale boot/charger IRQs.
  pinMode(kTwatchButtonPin, INPUT);
  if (gWatch->power->enableIRQ(AXP202_PEK_SHORTPRESS_IRQ | AXP202_PEK_LONGPRESS_IRQ,
                              true) != AXP_PASS) return false;
  gWatch->power->clearIRQ();
  if (gWatch->power->adc1Enable(AXP202_BATT_VOL_ADC1 | AXP202_BATT_CUR_ADC1,
                               true) != AXP_PASS) return false;
  watchInitAudio();
  return true;
}

static void boardUpdate() {
  // PMU and touchscreen inputs are polled in boardCaptureButtons().
}

static uint8_t watchTouchButtons() {
  if (!gWatch) return 0;
  int16_t x = 0;
  int16_t y = 0;
  if (!gWatch->getTouch(x, y) || y < kTwatchControlsY ||
      y >= gWatch->tft->height() || x < 0 || x >= gWatch->tft->width()) return 0;
  if (x < 90) return kBtnA_Held;
  if (x >= 150) return kBtnB_Held;
  // The middle OFF control provides the A+B hold used by M5 shutdown.
  return kBtnA_Held | kBtnB_Held;
}

static bool boardButtonAHeldAtBoot() {
  // The PMU IRQ is not a held-state signal. Only touch A can be held at boot.
  return watchTouchButtons() == kBtnA_Held;
}

// Library releases share version 1.4.2 but differ in this method's spelling.
// Prefer the corrected name; older copies include an extra 't' in "Longt".
template <typename Power>
static auto watchPekLongPressIrq(Power* power, int)
    -> decltype(power->isPEKLongPressIRQ()) {
  return power->isPEKLongPressIRQ();
}

template <typename Power>
static auto watchPekLongPressIrq(Power* power, long)
    -> decltype(power->isPEKLongtPressIRQ()) {
  return power->isPEKLongtPressIRQ();
}

static void boardCaptureButtons() {
  const uint8_t held = watchTouchButtons();
  const uint8_t pressed = held & ~gButtonHeld;
  if (pressed & kBtnA_Held) gButtonPressedEdge |= kBtnA_Edge;
  if (pressed & kBtnB_Held) gButtonPressedEdge |= kBtnB_Edge;
  gButtonHeld = held;

  // A PMU interrupt can also mean a charger/battery event. Classify the
  // actual PEK flags; never treat the IRQ line as a button held state.
  if (digitalRead(kTwatchButtonPin) != LOW) return;
  if (gWatch->power->readIRQ() != AXP_PASS) return;
  const bool longPress = watchPekLongPressIrq(gWatch->power, 0);
  if (gWatch->power->isPEKShortPressIRQ() && !longPress) {
    gButtonPressedEdge |= kBtnA_Edge;
  }
  gWatchShutdownRequested |= longPress;
  gWatch->power->clearIRQ();
}

static bool boardShutdownRequested() {
  return gWatchShutdownRequested;
}

static void boardPowerOff() {
  gWatch->shutdown();
}

static void playBlockingTone(float freq, uint32_t duration_ms) {
  if (!gWatchAudioReady) return;
  // Stereo 16-bit PCM, generated in small buffers without an audio library.
  static constexpr uint32_t kSampleRate = 16000;
  int16_t samples[256 * 2];
  uint32_t frame = 0;
  const uint32_t totalFrames = kSampleRate * duration_ms / 1000;
  while (frame < totalFrames) {
    const uint32_t count = (totalFrames - frame < 256) ? totalFrames - frame : 256;
    for (uint32_t i = 0; i < count; ++i) {
      const float phase = 6.28318530718f * freq * (frame + i) / kSampleRate;
      const int16_t sample = static_cast<int16_t>(std::sin(phase) * 6000.0f);
      samples[i * 2] = samples[i * 2 + 1] = sample;
    }
    size_t written = 0;
    if (i2s_write(I2S_NUM_0, samples, count * 2 * sizeof(int16_t), &written,
                  pdMS_TO_TICKS(100)) != ESP_OK || written != count * 2 * sizeof(int16_t)) break;
    frame += count;
  }
  // Drain the queued samples before clearing DMA (four 256-frame buffers).
  delay(64);
  i2s_zero_dma_buffer(I2S_NUM_0);
  delay(20);
}

static bool boardReadImu(float* ax, float* ay, float* az, float* gx, float* gy, float* gz) {
  if (!gWatch || !gWatch->bma) return false;
  Accel acc{};
  if (!gWatch->bma->getAccel(acc)) return false;

  *ax = static_cast<float>(acc.x) * kTwatchAccelToG;
  *ay = static_cast<float>(acc.y) * kTwatchAccelToG;
  *az = static_cast<float>(acc.z) * kTwatchAccelToG;
  *gx = 0.0f;
  *gy = 0.0f;
  *gz = 0.0f;
  return true;
}

static void boardGetPower(int* batteryPercent, bool* batteryKnown, bool* charging) {
  *batteryPercent = -1;
  *batteryKnown = false;
  *charging = false;
  if (!gWatch || !gWatch->power || !gWatch->power->isBatteryConnect()) return;

  const int pct = gWatch->power->getBattPercentage();
  if (pct >= 0 && pct <= 100) {
    *batteryPercent = pct;
    *batteryKnown = true;
  }
  *charging = gWatch->power->isChargeing();
}

static void boardDrawUi(bool force) {
  static uint32_t lastCheckMs = 0;
  static bool hasPrev = false;
  static uint8_t prevId = 0xFF;
  static int prevBattery = -999;
  static bool prevBatteryKnown = false;
  static bool prevCharging = false;
  static bool prevConnected = false;
  static bool prevTimeSynced = false;
  static uint8_t prevHeld = 0;

  const uint32_t now = millis();
  if (!force && (now - lastCheckMs) < kUiPeriodMs) return;
  lastCheckMs = now;

  if (!gWatch || !gWatch->tft) return;

  int battery = -1;
  bool batteryKnown = false;
  bool charging = false;
  boardGetPower(&battery, &batteryKnown, &charging);

  const bool changed =
      !hasPrev ||
      (prevId != gRole) ||
      (prevBattery != battery) ||
      (prevBatteryKnown != batteryKnown) ||
      (prevCharging != charging) ||
      (prevConnected != gConnected) ||
      (prevTimeSynced != gTimeSynced) ||
      (prevHeld != gButtonHeld);
  if (!force && !changed) return;

  DRAW_UI_COMMON(*gWatch->tft, battery, batteryKnown, charging);
  // A/B touch controls and an OFF control (hold for 1.2 s).
  auto& d = *gWatch->tft;
  d.fillRect(0, kTwatchControlsY, d.width(), d.height() - kTwatchControlsY, TFT_BLACK);
  d.drawRect(0, kTwatchControlsY, 90, 40, TFT_WHITE);
  d.drawRect(90, kTwatchControlsY, 60, 40, TFT_WHITE);
  d.drawRect(150, kTwatchControlsY, 90, 40, TFT_WHITE);
  d.setTextSize(2);
  d.setCursor(24, 212);
  d.print((gButtonHeld & kBtnA_Held) ? "A*" : "A");
  d.setCursor(102, 212);
  d.print("OFF");
  d.setCursor(174, 212);
  d.print((gButtonHeld & kBtnB_Held) ? "B*" : "B");

  hasPrev = true;
  prevId = gRole;
  prevBattery = battery;
  prevBatteryKnown = batteryKnown;
  prevCharging = charging;
  prevConnected = gConnected;
  prevTimeSynced = gTimeSynced;
  prevHeld = gButtonHeld;
}

static void boardPlayBootTone() {
  // C-E-G ascending: device just powered on.
  playBlockingTone(kFreqC4, 150);
  playBlockingTone(kFreqE4, 150);
  playBlockingTone(kFreqG4, 280);
}

static void boardPlayConnectTone() {
  // Brief high C5: a client just connected.
  playBlockingTone(kFreqC5, 100);
}

static void boardPlayDisconnectTone() {
  // G-E descending: BLE client disconnected. Shorter / less final than the
  // shutdown tone (G-C reserved for power-off).
  playBlockingTone(kFreqG4, 130);
  playBlockingTone(kFreqE4, 220);
}

static void boardPlayShutdownTone() {
  // G-C descending: device is powering off (BtnA+BtnB combo).
  playBlockingTone(kFreqG4, 150);
  playBlockingTone(kFreqC4, 280);
}
#endif

#undef DRAW_UI_COMMON

// ======================= BLE helpers =======================
static void setAdvertisingName(const String& name) {
  if (!gAdvertising) return;

  BLEAdvertisementData adv;
  adv.setFlags(0x06);  // general discoverable + BR/EDR not supported
  adv.setName(name.c_str());

  gAdvertising->setScanResponse(false);
  gAdvertising->setAdvertisementData(adv);
}

static void restartAdvertising() {
  if (!gAdvertising) return;
  gAdvertising->stop();
  delay(30);
  setAdvertisingName(gDeviceName);
  gAdvertising->start();
}

// ======================= BLE callbacks =======================
class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer* /*server*/) override {
    gConnected = true;
  }

  void onDisconnect(BLEServer* /*server*/) override {
    gConnected = false;
  }
};

static std::string bleValueToStdString(const std::string& v) {
  return v;
}

static std::string bleValueToStdString(const String& v) {
  return std::string(v.c_str(), v.length());
}

class TimeSyncCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic* ch) override {
    const auto raw = ch->getValue();
    const std::string v = bleValueToStdString(raw);  // keep embedded zeros
    if (v.size() < sizeof(uint64_t)) return;

    uint64_t epoch_ms = 0;
    std::memcpy(&epoch_ms, v.data(), sizeof(epoch_ms));  // little-endian
    gEpochOffsetMs = static_cast<int64_t>(epoch_ms) - static_cast<int64_t>(uptimeMs());
    gTimeSynced = true;
  }
};

// Atomic-ish edge-clear: snapshot and zero in a way that won't race with a
// later loop iteration setting an edge bit between the read and the clear.
static uint8_t consumeButtonEdges() {
  noInterrupts();
  const uint8_t edges = gButtonPressedEdge;
  gButtonPressedEdge = 0;
  interrupts();
  return edges;
}

// ======================= BLE setup =======================
static void setupBle() {
  BLEDevice::init(gDeviceName.c_str());
  BLEDevice::setMTU(64);  // >=39 for the 36B packet plus ATT overhead

  gServer = BLEDevice::createServer();
  gServer->setCallbacks(new ServerCallbacks());

  gService = gServer->createService(kServiceUUID);

  gImuChar = gService->createCharacteristic(
      kImuCharUUID,
      BLECharacteristic::PROPERTY_NOTIFY);
  gImuChar->addDescriptor(new BLE2902());

  gTimeChar = gService->createCharacteristic(
      kTimeCharUUID,
      BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  gTimeChar->setCallbacks(new TimeSyncCallbacks());

  gService->start();

  gAdvertising = gServer->getAdvertising();
  setAdvertisingName(gDeviceName);
  gAdvertising->start();
}

// ======================= Arduino =======================
void setup() {
#if IMU_BOARD_M5
  boardBegin();
#else
  Serial.begin(115200);
  if (!boardBegin()) {
    Serial.println("Board initialization failed; IMU broadcaster stopped.");
    while (true) delay(1000);
  }
#endif

  prefs.begin("imu_ble", false);
#ifdef IMU_ROLE_LOCK
  // Role is baked into the binary at compile time. Ignore any leftover NVS
  // value and ignore BtnA-at-boot. Mirror the locked role into NVS so any
  // external tooling that inspects the key sees a consistent value.
  gRole = kLockedRole;
  prefs.putUChar("role", gRole);
#else
  // Legacy runtime-toggle path. v0.1 used the NVS key "id" with values 0..3;
  // v0.2 uses key "role" with values 0..1. They live in different keys so a
  // v0.2 reflash is clean for fresh devices and a re-flash of a former v0.1
  // device just defaults to L.
  gRole = prefs.getUChar("role", kRoleL);
  if (gRole > kMaxRole) gRole = kRoleL;

  // Hold BtnA at boot to toggle role L<->R. Hardware-side action only; not a
  // BLE event. Safer than press-during-play because BtnA is reserved for
  // player-facing actions during the session.
  if (boardButtonAHeldAtBoot()) {
    gRole = static_cast<uint8_t>((gRole + 1) % (kMaxRole + 1));
    prefs.putUChar("role", gRole);
  }
#endif
  gDeviceName = makeDeviceName(gRole);

  setupBle();
  boardDrawUi(true);

  // Audible "I'm on" cue. Played at end of setup() so the BLE stack is up
  // by the time the user hears it; pairing can begin immediately after.
  boardPlayBootTone();
}

void loop() {
  boardUpdate();

  // Update button held/edge state every iteration so no presses are dropped
  // between BLE packet sends.
  boardCaptureButtons();

  // Typical ESP32 BLE pattern: restart advertising after disconnect.
  // Audible feedback fires on connect/disconnect transitions so the user
  // knows the link state without looking at the screen (handles may be
  // screenless in later prototypes).
  //
  // Order matters: play the disconnect tone BEFORE restartAdvertising().
  // restartAdvertising() bounces the BLE stack and can briefly hog CPU /
  // shared peripherals on some ESP32 + M5Unified combos, which would
  // delay or clip the tone if it ran after.
  if (!gConnected && gOldConnected) {
    gOldConnected = false;            // mark transition handled first
    boardPlayDisconnectTone();        // ~450ms blocking; LEDC PWM on GPIO 2
    delay(100);
    restartAdvertising();
  }
  if (gConnected && !gOldConnected) {
    gOldConnected = true;
    boardPlayConnectTone();
  }

#if IMU_BOARD_M5
  // Explicit "power off" gesture: hold BtnA + BtnB together for ~1.2 s.
  // Plays the G-C disconnect tone, then soft-poweroff via the AXP192.
  //
  // Why a button combo instead of M5.BtnPWR? On Plus 1.1 in this M5Unified
  // version, AXP192 PEK detection via BtnPWR didn't surface as a usable
  // pressedFor() / wasClicked() event. BtnA and BtnB on the other hand are
  // verified working (their state already flows into the BLE packet).
  //
  // The dedicated 6 s long-press of the side power button still works as
  // an emergency hardware shutdown — but is silent because AXP192 cuts
  // power before any firmware code can react. There is no software hook
  // for that path; only the explicit combo plays the tone.
  //
  // Note: while held, BtnA/BtnB edge bits will also fire on the BLE side.
  // The receiver (Phase 4) should debounce same-time A+B events as a
  // shutdown gesture rather than two independent presses.
  static uint32_t gComboHeldSinceMs = 0;
  static bool gPowerOffToneFired = false;
  const bool comboHeld = M5.BtnA.isPressed() && M5.BtnB.isPressed();
  if (comboHeld) {
    if (gComboHeldSinceMs == 0) {
      gComboHeldSinceMs = millis();
    } else if (!gPowerOffToneFired &&
               (millis() - gComboHeldSinceMs) > 1200) {
      gPowerOffToneFired = true;
      boardPlayShutdownTone();
      delay(80);
      M5.Power.powerOff();
    }
  } else {
    gComboHeldSinceMs = 0;
    gPowerOffToneFired = false;
  }
#else
  // T-WATCH maps its touchscreen OFF control to A+B and also accepts
  // a PMU long press for graceful shutdown.
  static uint32_t comboHeldSinceMs = 0;
  static bool comboWasHeld = false;
  static bool powerOffToneFired = false;
  const bool comboHeld = (gButtonHeld & (kBtnA_Held | kBtnB_Held)) ==
                         (kBtnA_Held | kBtnB_Held);
  const uint32_t now = millis();
  if (comboHeld && !comboWasHeld) comboHeldSinceMs = now;
  comboWasHeld = comboHeld;
  const bool comboShutdown = comboHeld && (now - comboHeldSinceMs) > 1200;
  if (!powerOffToneFired && (comboShutdown || boardShutdownRequested())) {
    powerOffToneFired = true;
    boardPlayShutdownTone();
    delay(80);
    boardPowerOff();
    // Do not resume advertising/streaming if USB keeps the MCU powered.
    while (true) delay(1000);
  }
#endif

  // UI refresh.
  boardDrawUi(false);

  // IMU + state streaming (packet v2, 36 bytes).
  if (gConnected && gImuChar) {
    float ax, ay, az, gx, gy, gz;
    if (boardReadImu(&ax, &ay, &az, &gx, &gy, &gz)) {
      const uint8_t edges = consumeButtonEdges();
      const uint8_t flags = gButtonHeld | edges;

      // Battery percent. Re-sampled on every packet — getBatteryLevel()
      // is cheap on M5Unified (just reads a cached ADC value). 0xFF
      // when the board doesn't expose a level.
      int batPct = -1;
      bool batKnown = false;
      bool _charging = false;
      boardGetPower(&batPct, &batKnown, &_charging);
      uint8_t batByte;
      if (!batKnown || batPct < 0) {
        batByte = kBatteryUnknown;
      } else if (batPct > 100) {
        batByte = 100;
      } else {
        batByte = static_cast<uint8_t>(batPct);
      }

      ImuPacketV2 pkt{
          ax, ay, az,
          gx, gy, gz,
          deviceTimeMs(),
          kPacketVersion,
          gRole,
          flags,
          batByte
      };
      gImuChar->setValue(reinterpret_cast<uint8_t*>(&pkt), sizeof(pkt));
      gImuChar->notify();
    }
    delay(kImuPeriodMs);
  } else {
    delay(10);
  }
}
