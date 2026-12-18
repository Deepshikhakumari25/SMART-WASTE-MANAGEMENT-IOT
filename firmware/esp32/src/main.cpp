// Smart Waste Management & Bin Level Detection System
// ESP32 + HC-SR04 telemetry node firmware.
//
// STATUS: statically reviewed reference implementation. It has NOT been
// compiled, flashed or validated against a physical ESP32 / HC-SR04 in this
// repository. Validate on a bench before deployment (see README.md).
//
// Data flow:
//   HC-SR04 echo -> distance_cm -> fill_percentage -> MQTT JSON
//   -> smartwaste/bin/{BIN_ID}/data   (telemetry, same schema as simulator)
//   -> smartwaste/bin/{BIN_ID}/alert  (advisory device alert; server owns state)
//
// The backend derives alerts, offline state, collections and predictions from
// the telemetry topic. Device alerts are advisory only and are ignored when
// they disagree with server-side state (e.g. OFFLINE alerts are always ignored).

#include <Arduino.h>

#if __has_include("config.h")
#include "config.h"
#else
#error "Missing include/config.h: copy include/config.example.h to include/config.h and edit it."
#endif

#include <ArduinoJson.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#if ENABLE_DHT
#include <DHT.h>
#endif

// ---------------------------------------------------------------------------
// Constants (mirror the backend's shared sensor / classification rules)
// ---------------------------------------------------------------------------
static constexpr float SPEED_OF_SOUND_CM_PER_US = 0.0343f;
static constexpr uint32_t WIFI_RETRY_INTERVAL_MS = 5000UL;
static constexpr uint32_t MQTT_RETRY_INTERVAL_MS = 3000UL;
static constexpr uint32_t NTP_SYNC_TIMEOUT_MS = 30000UL;
static constexpr uint32_t INDICATOR_BLINK_MS = 300UL;
static constexpr uint32_t BUZZER_BLINK_MS = 250UL;
static constexpr uint32_t MIN_VALID_EPOCH = 1700000000UL;  // 2023-11-14T22:13:20Z
static constexpr size_t MQTT_BUFFER_SIZE = 768;
static constexpr size_t PAYLOAD_BUFFER_SIZE = 512;

// Fill bands from backend/app/utils/classification.py:
//   NORMAL [0, 50)  MONITOR [50, 80)  ALMOST_FULL [80, 90)  CRITICAL [90, 100]
enum FillBand : int {
  BAND_NORMAL = 0,
  BAND_MONITOR = 1,
  BAND_ALMOST_FULL = 2,
  BAND_CRITICAL = 3,
};

enum class SensorOutcome : uint8_t {
  OK,
  NO_ECHO,
  OUT_OF_RANGE,
};

struct Measurement {
  SensorOutcome outcome;
  float distanceCm;
  float fillPercentage;
};

// ---------------------------------------------------------------------------
// Globals
// ---------------------------------------------------------------------------
static WiFiClient wifiClient;
static PubSubClient mqttClient(wifiClient);

#if ENABLE_DHT
static DHT dht(DHT_PIN, DHT_TYPE);
#endif

static uint32_t lastWifiAttemptMs = 0;
static uint32_t lastMqttAttemptMs = 0;
static uint32_t lastPublishMs = 0;
static bool ntpStarted = false;
static uint32_t ntpStartedMs = 0;
static bool clockWarned = false;

static char deviceUid[16] = "esp32";
static uint32_t messageSequence = 0;

// Server-relevant last known state (used only for advisory /alert messages).
static int lastAlertBand = -1;
static bool sensorErrorAlertSent = false;

static int indicatorMode = 4;  // 0..3 fill bands, 4 = offline / sensor error

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------
static void copyString(char *destination, size_t size, const char *source) {
  if (size == 0) {
    return;
  }
  strncpy(destination, source, size - 1);
  destination[size - 1] = '\0';
}

static float round2(float value) { return roundf(value * 100.0f) / 100.0f; }

static void buildMessageId(char *out, size_t outSize, uint32_t sequence) {
  snprintf(out, outSize, "esp32-%s-%lu", deviceUid, static_cast<unsigned long>(sequence));
}

static void writeLed(uint8_t pin, bool on) {
  digitalWrite(pin, on ? LED_ON_LEVEL : (LED_ON_LEVEL == HIGH ? LOW : HIGH));
}

static void writeBuzzer(bool on) {
  digitalWrite(BUZZER_PIN, on ? BUZZER_ON_LEVEL : (BUZZER_ON_LEVEL == HIGH ? LOW : HIGH));
}

static bool timeIsSynchronized() {
  time_t now = time(nullptr);
  return now >= static_cast<time_t>(MIN_VALID_EPOCH);
}

static void iso8601UtcNow(char *out, size_t outSize) {
  time_t now = time(nullptr);
  struct tm timeinfo;
  gmtime_r(&now, &timeinfo);
  strftime(out, outSize, "%Y-%m-%dT%H:%M:%SZ", &timeinfo);
}

static int fillToBand(float fillPercentage) {
  if (fillPercentage >= 90.0f) {
    return BAND_CRITICAL;
  }
  if (fillPercentage >= 80.0f) {
    return BAND_ALMOST_FULL;
  }
  if (fillPercentage >= 50.0f) {
    return BAND_MONITOR;
  }
  return BAND_NORMAL;
}

static const char *bandStatusName(int band) {
  switch (band) {
    case BAND_MONITOR:
      return "MONITOR";
    case BAND_ALMOST_FULL:
      return "ALMOST_FULL";
    case BAND_CRITICAL:
      return "CRITICAL";
    default:
      return "NORMAL";
  }
}

// Advisory alert type for a band; NORMAL has no alert (the server resolves
// previous band alerts when fill drops back into NORMAL).
static const char *bandAlertType(int band) {
  switch (band) {
    case BAND_MONITOR:
      return "MONITOR";
    case BAND_ALMOST_FULL:
      return "ALMOST_FULL";
    case BAND_CRITICAL:
      return "CRITICAL";
    default:
      return nullptr;
  }
}

// ---------------------------------------------------------------------------
// HC-SR04 measurement
// ---------------------------------------------------------------------------
static bool echoToDistanceCm(unsigned long echoTimeUs, float &distanceCm) {
  if (echoTimeUs == 0 || echoTimeUs >= HC_SR04_ECHO_TIMEOUT_US) {
    return false;
  }
  const float distance = (static_cast<float>(echoTimeUs) * SPEED_OF_SOUND_CM_PER_US) / 2.0f;
  if (!isfinite(distance) || distance <= 0.0f) {
    return false;
  }
  distanceCm = round2(distance);
  return true;
}

// Takes HC_SR04_SAMPLE_COUNT valid echoes (up to twice as many trigger
// attempts), sorts them and returns the median distance.
static bool readMedianDistanceCm(float &medianDistanceCm) {
  float samples[HC_SR04_SAMPLE_COUNT];
  int validCount = 0;
  const int maxAttempts = HC_SR04_SAMPLE_COUNT * 2;

  for (int attempt = 0; attempt < maxAttempts && validCount < HC_SR04_SAMPLE_COUNT; ++attempt) {
    digitalWrite(HC_SR04_TRIG_PIN, LOW);
    delayMicroseconds(2);
    digitalWrite(HC_SR04_TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(HC_SR04_TRIG_PIN, LOW);

    const unsigned long echoTimeUs = pulseIn(HC_SR04_ECHO_PIN, HIGH, HC_SR04_ECHO_TIMEOUT_US);
    float distanceCm = 0.0f;
    if (echoToDistanceCm(echoTimeUs, distanceCm)) {
      samples[validCount++] = distanceCm;
    }
    // Let the previous ultrasonic burst fade before the next trigger.
    delay(HC_SR04_SAMPLE_DELAY_MS);
  }

  if (validCount == 0) {
    return false;
  }

  // Insertion sort: the sample count is tiny (<= 5).
  for (int i = 1; i < validCount; ++i) {
    const float key = samples[i];
    int j = i - 1;
    while (j >= 0 && samples[j] > key) {
      samples[j + 1] = samples[j];
      --j;
    }
    samples[j + 1] = key;
  }

  if (validCount % 2 == 1) {
    medianDistanceCm = samples[validCount / 2];
  } else {
    medianDistanceCm = round2((samples[validCount / 2 - 1] + samples[validCount / 2]) / 2.0f);
  }
  return true;
}

// Uses the same formula as backend/app/utils/sensor.py:
//   fill_percentage = ((bin_depth_cm - distance_cm) / bin_depth_cm) * 100
// A valid fill is 0..100 clamped. Distance outside [SENSOR_MIN_CM, SENSOR_MAX_CM]
// is reported as OUT_OF_RANGE and never interpreted as a full bin.
static Measurement measureBin() {
  Measurement result{SensorOutcome::NO_ECHO, NAN, NAN};

  float distanceCm = NAN;
  if (!readMedianDistanceCm(distanceCm)) {
    result.outcome = SensorOutcome::NO_ECHO;
    return result;
  }

  result.distanceCm = distanceCm;
  if (distanceCm < SENSOR_MIN_CM || distanceCm > SENSOR_MAX_CM) {
    result.outcome = SensorOutcome::OUT_OF_RANGE;
    return result;
  }

  float fill = ((BIN_DEPTH_CM - distanceCm) / BIN_DEPTH_CM) * 100.0f;
  if (fill < 0.0f) {
    fill = 0.0f;
  } else if (fill > 100.0f) {
    fill = 100.0f;
  }
  result.outcome = SensorOutcome::OK;
  result.fillPercentage = round2(fill);
  return result;
}

// ---------------------------------------------------------------------------
// Optional temperature / humidity
// ---------------------------------------------------------------------------
static void readEnvironment(bool &hasTemperature, float &temperatureC, bool &hasHumidity,
                            float &humidityPct) {
  hasTemperature = false;
  hasHumidity = false;
  temperatureC = NAN;
  humidityPct = NAN;

#if ENABLE_DHT
  const float t = dht.readTemperature();
  const float h = dht.readHumidity();
  if (!isnan(t) && isfinite(t) && t >= -50.0f && t <= 125.0f) {
    temperatureC = round2(t);
    hasTemperature = true;
  }
  if (!isnan(h) && isfinite(h) && h >= 0.0f && h <= 100.0f) {
    humidityPct = round2(h);
    hasHumidity = true;
  }
#endif
}

// ---------------------------------------------------------------------------
// Wi-Fi / MQTT / NTP
// ---------------------------------------------------------------------------
static bool ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    return true;
  }
  const uint32_t now = millis();
  if (lastWifiAttemptMs == 0 || now - lastWifiAttemptMs >= WIFI_RETRY_INTERVAL_MS) {
    lastWifiAttemptMs = now;
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.println(F("[wifi] connecting..."));
  }
  return false;
}

static bool ensureMqtt() {
  if (!mqttClient.connected()) {
    const uint32_t now = millis();
    if (lastMqttAttemptMs == 0 || now - lastMqttAttemptMs >= MQTT_RETRY_INTERVAL_MS) {
      lastMqttAttemptMs = now;
      Serial.print(F("[mqtt] connecting to "));
      Serial.print(MQTT_BROKER_HOST);
      Serial.print(':');
      Serial.println(MQTT_PORT);

      bool connected = false;
      if (strlen(MQTT_USERNAME) > 0) {
        connected = mqttClient.connect(MQTT_CLIENT_ID, MQTT_USERNAME, MQTT_PASSWORD);
      } else {
        connected = mqttClient.connect(MQTT_CLIENT_ID);
      }
      if (connected) {
        Serial.println(F("[mqtt] connected"));
      } else {
        Serial.print(F("[mqtt] connect failed, state="));
        Serial.println(mqttClient.state());
      }
    }
    return false;
  }
  return true;
}

static void ensureNtpStarted() {
  if (ntpStarted) {
    return;
  }
  ntpStarted = true;
  ntpStartedMs = millis();
  configTime(0, 0, NTP_SERVER_1, NTP_SERVER_2);
  Serial.println(F("[time] NTP sync requested"));
}

static bool publishMqtt(const char *topic, const char *payload) {
  if (!mqttClient.connected()) {
    return false;
  }
  return mqttClient.publish(topic, reinterpret_cast<const uint8_t *>(payload), strlen(payload), false);
}

// ---------------------------------------------------------------------------
// Device alert topic (advisory; backend reconciles against its own state)
// ---------------------------------------------------------------------------
static void publishThresholdDeviceAlert(int band, float fillPercentage) {
#if DEVICE_ALERTS_ENABLED
  const char *alertType = bandAlertType(band);
  if (alertType == nullptr) {
    return;
  }

  char timestamp[32];
  char messageId[64];
  char topic[96];
  char message[160];
  char payload[PAYLOAD_BUFFER_SIZE];

  iso8601UtcNow(timestamp, sizeof(timestamp));
  buildMessageId(messageId, sizeof(messageId), ++messageSequence);
  snprintf(topic, sizeof(topic), "%s/%s/alert", MQTT_TOPIC_PREFIX, BIN_ID);
  snprintf(message, sizeof(message),
           "Bin %s reached %s at %.2f%% fill (device-reported, advisory)", BIN_ID, alertType,
           static_cast<double>(fillPercentage));

  JsonDocument doc;
  doc["bin_id"] = BIN_ID;
  doc["alert_type"] = alertType;
  doc["fill_percentage"] = fillPercentage;
  doc["message"] = message;
  doc["sensor_status"] = "OK";
  doc["timestamp"] = timestamp;
  doc["message_id"] = messageId;

  const size_t length = serializeJson(doc, payload, sizeof(payload));
  if (length == 0 || length >= sizeof(payload)) {
    Serial.println(F("[alert] payload serialization failed"));
    return;
  }
  if (!publishMqtt(topic, payload)) {
    Serial.println(F("[alert] publish failed"));
  }
#else
  (void)band;
  (void)fillPercentage;
#endif
}

static void publishSensorErrorDeviceAlert(SensorOutcome outcome) {
#if DEVICE_ALERTS_ENABLED
  const char *sensorStatus = (outcome == SensorOutcome::OUT_OF_RANGE) ? "OUT_OF_RANGE" : "NO_ECHO";

  char timestamp[32];
  char messageId[64];
  char topic[96];
  char message[160];
  char payload[PAYLOAD_BUFFER_SIZE];

  iso8601UtcNow(timestamp, sizeof(timestamp));
  buildMessageId(messageId, sizeof(messageId), ++messageSequence);
  snprintf(topic, sizeof(topic), "%s/%s/alert", MQTT_TOPIC_PREFIX, BIN_ID);
  snprintf(message, sizeof(message), "Bin %s sensor fault: %s", BIN_ID, sensorStatus);

  JsonDocument doc;
  doc["bin_id"] = BIN_ID;
  doc["alert_type"] = "SENSOR_ERROR";
  doc["fill_percentage"] = nullptr;
  doc["message"] = message;
  doc["sensor_status"] = sensorStatus;
  doc["timestamp"] = timestamp;
  doc["message_id"] = messageId;

  const size_t length = serializeJson(doc, payload, sizeof(payload));
  if (length == 0 || length >= sizeof(payload)) {
    Serial.println(F("[alert] payload serialization failed"));
    return;
  }
  if (!publishMqtt(topic, payload)) {
    Serial.println(F("[alert] publish failed"));
  }
#else
  (void)outcome;
#endif
}

// ---------------------------------------------------------------------------
// Telemetry publish (smartwaste/bin/{BIN_ID}/data)
// ---------------------------------------------------------------------------
static void publishTelemetry() {
  Measurement measurement = measureBin();

  bool hasTemperature = false;
  bool hasHumidity = false;
  float temperatureC = NAN;
  float humidityPct = NAN;
  readEnvironment(hasTemperature, temperatureC, hasHumidity, humidityPct);

  char timestamp[32];
  char messageId[64];
  char topic[96];
  char payload[PAYLOAD_BUFFER_SIZE];

  iso8601UtcNow(timestamp, sizeof(timestamp));
  buildMessageId(messageId, sizeof(messageId), ++messageSequence);
  snprintf(topic, sizeof(topic), "%s/%s/data", MQTT_TOPIC_PREFIX, BIN_ID);

  JsonDocument doc;
  doc["bin_id"] = BIN_ID;
  doc["timestamp"] = timestamp;
  doc["message_id"] = messageId;
  if (hasTemperature) {
    doc["temperature"] = temperatureC;
  }
  if (hasHumidity) {
    doc["humidity"] = humidityPct;
  }

  int band = -1;
  if (measurement.outcome == SensorOutcome::OK) {
    band = fillToBand(measurement.fillPercentage);
    doc["sensor_status"] = "OK";
    doc["distance_cm"] = measurement.distanceCm;
    doc["fill_percentage"] = measurement.fillPercentage;
    doc["status"] = bandStatusName(band);
  } else {
    // Error events carry null distance/fill so an invalid echo can never be
    // read as a full bin by any consumer.
    doc["sensor_status"] =
        (measurement.outcome == SensorOutcome::OUT_OF_RANGE) ? "OUT_OF_RANGE" : "NO_ECHO";
    doc["distance_cm"] = nullptr;
    doc["fill_percentage"] = nullptr;
    doc["status"] = "OFFLINE";
  }

  const size_t length = serializeJson(doc, payload, sizeof(payload));
  if (length == 0 || length >= sizeof(payload)) {
    Serial.println(F("[telemetry] payload serialization failed"));
    indicatorMode = 4;
    return;
  }

  const bool published = publishMqtt(topic, payload);
  Serial.print(F("[telemetry] "));
  Serial.print(published ? F("published ") : F("FAILED "));
  Serial.println(payload);

  if (measurement.outcome == SensorOutcome::OK) {
    sensorErrorAlertSent = false;
    indicatorMode = band;

    // Publish an advisory band alert only when the band changes into a
    // threshold band. The backend raises / resolves its own alerts from the
    // telemetry topic and deduplicates or ignores device alerts.
    if (published && band != lastAlertBand && band > BAND_NORMAL) {
      publishThresholdDeviceAlert(band, measurement.fillPercentage);
    }
    lastAlertBand = band;
  } else {
    indicatorMode = 4;
    if (published && !sensorErrorAlertSent) {
      publishSensorErrorDeviceAlert(measurement.outcome);
      sensorErrorAlertSent = true;
    }
    // Re-evaluate the band on recovery; the server deduplicates if needed.
    lastAlertBand = -1;
  }
}

// ---------------------------------------------------------------------------
// Status LEDs and buzzer
// ---------------------------------------------------------------------------
static void updateIndicators() {
  const uint32_t now = millis();
  const bool slowBlink = ((now / INDICATOR_BLINK_MS) % 2UL) == 0UL;
  const bool buzzerBlink = ((now / BUZZER_BLINK_MS) % 2UL) == 0UL;

  bool green = false;
  bool yellow = false;
  bool red = false;
  bool buzzer = false;

  switch (indicatorMode) {
    case BAND_NORMAL:
      green = true;
      break;
    case BAND_MONITOR:
      yellow = true;
      break;
    case BAND_ALMOST_FULL:
      yellow = slowBlink;
      buzzer = buzzerBlink;
      break;
    case BAND_CRITICAL:
      red = slowBlink;
      buzzer = buzzerBlink;
      break;
    default:  // offline / sensor error
      red = slowBlink;
      break;
  }

  writeLed(STATUS_LED_GREEN_PIN, green);
  writeLed(STATUS_LED_YELLOW_PIN, yellow);
  writeLed(STATUS_LED_RED_PIN, red);
  writeBuzzer(buzzer);
}

// ---------------------------------------------------------------------------
// Arduino entry points
// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(200);

  pinMode(STATUS_LED_GREEN_PIN, OUTPUT);
  pinMode(STATUS_LED_YELLOW_PIN, OUTPUT);
  pinMode(STATUS_LED_RED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  writeLed(STATUS_LED_GREEN_PIN, false);
  writeLed(STATUS_LED_YELLOW_PIN, false);
  writeLed(STATUS_LED_RED_PIN, false);
  writeBuzzer(false);

  pinMode(HC_SR04_TRIG_PIN, OUTPUT);
  pinMode(HC_SR04_ECHO_PIN, INPUT);
  digitalWrite(HC_SR04_TRIG_PIN, LOW);

#if ENABLE_DHT
  dht.begin();
#endif

  const uint64_t chipId = ESP.getEfuseMac();
  snprintf(deviceUid, sizeof(deviceUid), "%06lX",
           static_cast<unsigned long>(chipId & 0xFFFFFFULL));

  Serial.println();
  Serial.println(F("Smart Waste Management - ESP32 bin node"));
  Serial.print(F("[boot] bin_id="));
  Serial.print(BIN_ID);
  Serial.print(F(" depth_cm="));
  Serial.print(BIN_DEPTH_CM);
  Serial.print(F(" sensor_range_cm=["));
  Serial.print(SENSOR_MIN_CM);
  Serial.print(F(", "));
  Serial.print(SENSOR_MAX_CM);
  Serial.println(F("]"));

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  mqttClient.setServer(MQTT_BROKER_HOST, MQTT_PORT);
  mqttClient.setKeepAlive(30);
  mqttClient.setSocketTimeout(5);
  mqttClient.setBufferSize(MQTT_BUFFER_SIZE);

  ensureNtpStarted();
  indicatorMode = 4;
  lastPublishMs = millis();  // first measurement after one interval
}

void loop() {
  if (!ensureWifi()) {
    indicatorMode = 4;
    updateIndicators();
    mqttClient.loop();
    delay(20);
    return;
  }

  ensureNtpStarted();

  if (!mqttClient.connected()) {
    ensureMqtt();
  }
  mqttClient.loop();

  if (!timeIsSynchronized()) {
    indicatorMode = 4;
    updateIndicators();
    if (!clockWarned && millis() - ntpStartedMs > NTP_SYNC_TIMEOUT_MS) {
      clockWarned = true;
      Serial.println(F("[time] NTP not synchronized yet; telemetry paused"));
    }
    delay(20);
    return;
  }

  if (!ensureMqtt()) {
    indicatorMode = 4;
    updateIndicators();
    delay(20);
    return;
  }

  const uint32_t now = millis();
  if (now - lastPublishMs >= PUBLISH_INTERVAL_MS) {
    lastPublishMs = now;
    publishTelemetry();
  }

  updateIndicators();
  delay(20);
}
