/*
  M5StickC Plus2 hand dance broadcaster.
  Adapted from ~/Desktop/ropeflow_broadcaster-2.ino, preserving its M5 display,
  role/pair naming, BLE packets, button events and connection sounds.
  Original: SoniqFlow ropeflow v0.2, forked from
  Music-Intelligence-Lab/M5StickCPlus2-Bluetooth-Data-Broadcaster (5d6c625).

  No T-Watch backend. Flash left/right with IMU_ROLE_LOCK_L / IMU_ROLE_LOCK_R;
  default role is L, default pair is 00. Both flags together are rejected.
  Packet: <6fQ4B>, 36 bytes: accel XYZ (g), gyro XYZ (deg/s), epoch ms,
  version=2, role (0=L / 1=R), A/B held/edge flags, battery (255 unknown).
  Button bits: A held=1, B held=2, A pressed=8, B pressed=16.
*/
#include <Preferences.h>
#include <BLEAdvertising.h>
#include <BLE2902.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <M5Unified.h>
#include <esp_timer.h>
#include <cstring>
#include <string>

#if defined(IMU_ROLE_LOCK_L) && defined(IMU_ROLE_LOCK_R)
#error "Select only one L/R role"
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
// Pass the role flag through your Arduino build, or edit the default below.
// See firmware/README.md. Each stick must have a different role.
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
// more than one pair is powered on. Override with IMU_PAIR_ID if needed.
// This performance expects pair "00"; use the default for both hand sticks.
#ifndef IMU_PAIR_ID
#define IMU_PAIR_ID "00"
#endif

// button_flags bit layout (also documented in the file header)
static constexpr uint8_t kBtnA_Held = 0x01;
static constexpr uint8_t kBtnB_Held = 0x02;
static constexpr uint8_t kBtnA_Edge = 0x08;
static constexpr uint8_t kBtnB_Edge = 0x10;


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

volatile bool gConnected = false;
bool gOldConnected = false;

// ======================= Time sync (epoch_ms = uptime_ms + offset_ms) =======================
portMUX_TYPE gClockMux = portMUX_INITIALIZER_UNLOCKED;
int64_t gEpochOffsetMs = 0;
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
                          // level.
};
#pragma pack(pop)
static constexpr uint8_t kBatteryUnknown = 0xFF;

static_assert(sizeof(ImuPacketV2) == 36,
              "ImuPacketV2 must be 36 bytes (6 floats + uint64 + 4 bytes).");

static uint64_t uptimeMs() {
  return static_cast<uint64_t>(esp_timer_get_time() / 1000ULL);
}

static uint64_t deviceTimeMs() {
  portENTER_CRITICAL(&gClockMux);
  int64_t offset = gEpochOffsetMs;
  portEXIT_CRITICAL(&gClockMux);
  int64_t t = static_cast<int64_t>(uptimeMs()) + offset;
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
  return "M5StickC+2";
}

static bool boardHasGyro() {
  return true;
}

#define DRAW_UI_COMMON(DISP, BATTERY_PERCENT, BATTERY_KNOWN, CHARGING)            \
  do {                                                                             \
    (DISP).fillScreen(TFT_BLACK);                                                  \
    (DISP).setTextColor(TFT_WHITE, TFT_BLACK);                                     \
                                                                                   \
    (DISP).setTextSize(2);                                                         \
    (DISP).setCursor(0, 0);                                                        \
    (DISP).println(boardName());                                                \
    (DISP).printf("ROLE: %s\n", roleLabel(gRole));                                 \
    (DISP).printf("PAIR: %s\n", IMU_PAIR_ID);                    \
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
static bool boardReadImu(float* ax, float* ay, float* az, float* gx, float* gy, float* gz);
static void boardGetPower(int* batteryPercent, bool* batteryKnown, bool* charging);
static void boardDrawUi(bool force = false);
static void boardPlayBootTone();        // C-E-G ascending — "device on"
static void boardPlayConnectTone();     // short C5 — "client connected"
static void boardPlayDisconnectTone();  // G-E descending — "client gone"
static void boardPlayShutdownTone();    // G-C descending — "device powering off"

// M5 buzzer helpers.
static void buzzerInit();
static void playBlockingTone(float freq, uint32_t duration_ms);

M5Canvas gCanvas(&M5.Display);
bool gCanvasReady = false;

static bool boardBegin() {
  auto cfg = M5.config();
  cfg.clear_display = true;
  cfg.internal_spk = true;   // enable the board's buzzer/speaker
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
  M5.Imu.update();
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
//   BUZZER_USE_LEDC = 0  — use M5.Speaker.tone() (StickS3 default)
//   BUZZER_USE_LEDC = 1             — bypass M5.Speaker and drive the Plus 1.1
//                                     piezo directly via the ESP32 LEDC PWM
//                                     peripheral on GPIO 2 (legacy default).
//
// Keep direct GPIO 2 output for existing Plus builds. StickS3 uses an ES8311
// audio codec and an I2S speaker; GPIO 2 is an expansion pin, not its buzzer.
// A compiler define can still override the default for a custom build.
#ifndef BUZZER_USE_LEDC
#if defined(ARDUINO_M5STACK_STICKS3)
#define BUZZER_USE_LEDC 0
#else
#define BUZZER_USE_LEDC 1
#endif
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

#else  // M5.Speaker backend

static void buzzerInit() {
  // Explicit init in case M5.begin() didn't bring up the speaker on
  // some Plus 1.1 / M5Unified version combinations.
  M5.Speaker.begin();
#if defined(ARDUINO_M5STACK_STICKS3)
  // M5Stack recommends <75% volume on battery to avoid power-related resets.
  M5.Speaker.setVolume(180);
#else
  M5.Speaker.setVolume(220);
#endif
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
    gTimeSynced = false;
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
    const int64_t offset = static_cast<int64_t>(epoch_ms) - static_cast<int64_t>(uptimeMs());
    portENTER_CRITICAL(&gClockMux);
    gEpochOffsetMs = offset;
    portEXIT_CRITICAL(&gClockMux);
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
  boardBegin();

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

  // Explicit "power off" gesture: hold BtnA + BtnB together for ~1.2 s.
  // Plays the G-C disconnect tone, then powers off through M5Unified.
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
      while (true) delay(1000);
    }
  } else {
    gComboHeldSinceMs = 0;
    gPowerOffToneFired = false;
  }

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
