// Smart Waste Management & Bin Level Detection System
// Wokwi ESP32 + HC-SR04 virtual hardware node
//
// STATUS: static reference only. This sketch was NOT compiled or executed in
// this repository's verification runs (no PlatformIO/Arduino toolchain or
// Wokwi CLI was available). It is NOT evidence of physical hardware behaviour.
//
// It publishes the same MQTT wire format as the Python simulator and the
// physical firmware:
//   smartwaste/bin/{BIN_ID}/data   -> TelemetryPayload
//   smartwaste/bin/{BIN_ID}/alert  -> AlertPayload (advisory)
// See backend/app/schemas/telemetry.py and docs/api/api_reference.md.
//
// Wiring (diagram.json):
//   HC-SR04 VCC -> ESP32 5V, GND -> GND
//   HC-SR04 TRIG -> GPIO5
//   HC-SR04 ECHO -> 1k resistor -> GPIO18, and 2k resistor from that node to GND
//   (the 1k/2k divider turns the sensor's 5V echo into ~3.33V, safe for the ESP32)

#include <Arduino.h>
#include <ArduinoJson.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <time.h>

#if __has_include("config.h")
#include "config.h"
#endif

// --------------------------------------------------------------------------
// Defaults (override them in include/config.h; no credentials are committed)
// --------------------------------------------------------------------------
#ifndef WIFI_SSID
#define WIFI_SSID "Wokwi-GUEST"
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif
#ifndef WIFI_CHANNEL
#define WIFI_CHANNEL 6
#endif

// Free path: a public broker reachable through Wokwi's public gateway.
// Paid path: Wokwi Private IoT Gateway, then use "host.wokwi.internal".
#ifndef MQTT_BROKER_HOST
#define MQTT_BROKER_HOST "broker.hivemq.com"
#endif
#ifndef MQTT_PORT
#define MQTT_PORT 1883
#endif
#ifndef MQTT_CLIENT_ID
#define MQTT_CLIENT_ID "smartwaste-wokwi-bin001"
#endif
#ifndef MQTT_USERNAME
#define MQTT_USERNAME ""
#endif
#ifndef MQTT_PASSWORD
#define MQTT_PASSWORD ""
#endif
#ifndef MQTT_TOPIC_PREFIX
#define MQTT_TOPIC_PREFIX "smartwaste/bin"
#endif

#ifndef BIN_ID
#define BIN_ID "BIN001"
#endif
#ifndef BIN_DEPTH_CM
#define BIN_DEPTH_CM 40.0f
#endif
#ifndef SENSOR_MIN_CM
#define SENSOR_MIN_CM 2.0f
#endif
#ifndef SENSOR_MAX_CM
#define SENSOR_MAX_CM 45.0f
#endif

#ifndef HC_SR04_TRIG_PIN
#define HC_SR04_TRIG_PIN 5
#endif
#ifndef HC_SR04_ECHO_PIN
#define HC_SR04_ECHO_PIN 18
#endif
#ifndef HC_SR04_SAMPLE_COUNT
#define HC_SR04_SAMPLE_COUNT 5
#endif
#ifndef HC_SR04_SAMPLE_DELAY_MS
#define HC_SR04_SAMPLE_DELAY_MS 60
#endif
#ifndef HC_SR04_ECHO_TIMEOUT_US
#define HC_SR04_ECHO_TIMEOUT_US 30000UL
#endif

#ifndef PUBLISH_INTERVAL_MS
#define PUBLISH_INTERVAL_MS 5000UL
#endif
#ifndef DEVICE_ALERTS_ENABLED
#define DEVICE_ALERTS_ENABLED 1
#endif
#ifndef NTP_SERVER_1
#define NTP_SERVER_1 "pool.ntp.org"
#endif
#ifndef NTP_SERVER_2
#define NTP_SERVER_2 "time.nist.gov"
#endif
#ifndef NTP_SYNC_TIMEOUT_MS
#define NTP_SYNC_TIMEOUT_MS 30000UL
#endif

#if HC_SR04_SAMPLE_COUNT < 1
#error "HC_SR04_SAMPLE_COUNT must be at least 1"
#endif
static_assert(BIN_DEPTH_CM > 0.0f, "BIN_DEPTH_CM must be greater than zero");

// --------------------------------------------------------------------------
// Shared constants (match backend/app/utils/sensor.py and classification.py)
// --------------------------------------------------------------------------
static constexpr float SPEED_OF_SOUND_CM_PER_US = 0.0343f;
static constexpr float FILL_MONITOR = 50.0f;
static constexpr float FILL_ALMOST_FULL = 80.0f;
static constexpr float FILL_CRITICAL = 90.0f;
static constexpr uint32_t WIFI_RETRY_MS = 5000UL;
static constexpr uint32_t MQTT_RETRY_MS = 5000UL;

enum FillBand { BAND_NORMAL, BAND_MONITOR, BAND_ALMOST_FULL, BAND_CRITICAL };

WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);

static uint32_t telemetrySequence = 0;
static uint32_t alertSequence = 0;
static uint32_t lastPublishMs = 0;
static uint32_t lastWifiAttemptMs = 0;
static uint32_t lastMqttAttemptMs = 0;
static bool wifiAttempted = false;
static bool mqttAttempted = false;
static bool ntpStarted = false;
static uint32_t ntpStartedMs = 0;
static bool clockWarned = false;
static int lastAlertBand = -1;

// --------------------------------------------------------------------------
// Sensor math (identical formulas to the backend)
// --------------------------------------------------------------------------
static float round2(float value) { return roundf(value * 100.0f) / 100.0f; }

static FillBand classifyFill(float fill) {
  if (fill < FILL_MONITOR) return BAND_NORMAL;
  if (fill < FILL_ALMOST_FULL) return BAND_MONITOR;
  if (fill < FILL_CRITICAL) return BAND_ALMOST_FULL;
  return BAND_CRITICAL;
}

static const char *bandStatus(FillBand band) {
  switch (band) {
    case BAND_NORMAL: return "NORMAL";
    case BAND_MONITOR: return "MONITOR";
    case BAND_ALMOST_FULL: return "ALMOST_FULL";
    case BAND_CRITICAL: return "CRITICAL";
    default: return "OFFLINE";
  }
}

static const char *bandAlertType(FillBand band) {
  switch (band) {
    case BAND_MONITOR: return "MONITOR";
    case BAND_ALMOST_FULL: return "ALMOST_FULL";
    case BAND_CRITICAL: return "CRITICAL";
    default: return nullptr;
  }
}

static float calculateFillPercentage(float distanceCm) {
  float fill = ((BIN_DEPTH_CM - distanceCm) / BIN_DEPTH_CM) * 100.0f;
  if (fill < 0.0f) fill = 0.0f;
  if (fill > 100.0f) fill = 100.0f;
  return round2(fill);
}

// --------------------------------------------------------------------------
// HC-SR04 sampling with median filter
// --------------------------------------------------------------------------
static bool readEchoDistanceCm(float &distanceCm) {
  digitalWrite(HC_SR04_TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(HC_SR04_TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(HC_SR04_TRIG_PIN, LOW);

  const unsigned long echoUs = pulseIn(HC_SR04_ECHO_PIN, HIGH, HC_SR04_ECHO_TIMEOUT_US);
  if (echoUs == 0 || echoUs >= HC_SR04_ECHO_TIMEOUT_US) return false;
  const float distance = (static_cast<float>(echoUs) * SPEED_OF_SOUND_CM_PER_US) / 2.0f;
  if (!isfinite(distance) || distance <= 0.0f) return false;
  distanceCm = round2(distance);
  return true;
}

// Collects up to HC_SR04_SAMPLE_COUNT valid echoes and returns their median
// (mean of the two middle values for an even count).
static bool readMedianDistanceCm(float &medianDistanceCm) {
  float samples[HC_SR04_SAMPLE_COUNT];
  int validCount = 0;
  const int maxAttempts = HC_SR04_SAMPLE_COUNT * 2;
  for (int attempt = 0; attempt < maxAttempts && validCount < HC_SR04_SAMPLE_COUNT; ++attempt) {
    float distance = 0.0f;
    if (readEchoDistanceCm(distance)) samples[validCount++] = distance;
    delay(HC_SR04_SAMPLE_DELAY_MS);
  }
  if (validCount == 0) return false;

  for (int i = 1; i < validCount; ++i) {  // insertion sort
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
    medianDistanceCm =
        round2((samples[validCount / 2 - 1] + samples[validCount / 2]) / 2.0f);
  }
  return true;
}

// --------------------------------------------------------------------------
// Time (NTP) - the backend rejects timestamps too far in the future
// --------------------------------------------------------------------------
static bool clockIsValid() {
  return time(nullptr) > 1700000000;  // after 2023-11
}

static void formatIsoUtc(char *out, size_t outSize) {
  const time_t now = time(nullptr);
  struct tm timeinfo;
  gmtime_r(&now, &timeinfo);
  strftime(out, outSize, "%Y-%m-%dT%H:%M:%SZ", &timeinfo);
}

static void ensureNtpStarted() {
  if (ntpStarted) return;
  ntpStarted = true;
  ntpStartedMs = millis();
  configTime(0, 0, NTP_SERVER_1, NTP_SERVER_2);
  Serial.println(F("[time] NTP sync requested"));
}

// --------------------------------------------------------------------------
// Wi-Fi / MQTT (non-blocking reconnects)
// --------------------------------------------------------------------------
static void ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  if (wifiAttempted && millis() - lastWifiAttemptMs < WIFI_RETRY_MS) return;
  wifiAttempted = true;
  lastWifiAttemptMs = millis();
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD, WIFI_CHANNEL);
  Serial.printf("[wifi] connecting to %s\n", WIFI_SSID);
}

static void ensureMqtt() {
  if (WiFi.status() != WL_CONNECTED || mqttClient.connected()) return;
  if (mqttAttempted && millis() - lastMqttAttemptMs < MQTT_RETRY_MS) return;
  mqttAttempted = true;
  lastMqttAttemptMs = millis();

  char clientId[64];
  snprintf(clientId, sizeof(clientId), "%s-%04X", MQTT_CLIENT_ID,
           static_cast<uint16_t>(ESP.getEfuseMac() & 0xFFFF));
  const bool connected = strlen(MQTT_USERNAME) > 0
                             ? mqttClient.connect(clientId, MQTT_USERNAME, MQTT_PASSWORD)
                             : mqttClient.connect(clientId);
  if (connected) {
    Serial.printf("[mqtt] connected to %s:%d\n", MQTT_BROKER_HOST, MQTT_PORT);
  } else {
    Serial.printf("[mqtt] connect failed rc=%d\n", mqttClient.state());
  }
}

static bool publishMqtt(const char *topic, const char *payload) {
  if (!mqttClient.connected()) return false;
  return mqttClient.publish(topic, payload);
}

// --------------------------------------------------------------------------
// Publishing (wire format shared with the simulator and physical firmware)
// --------------------------------------------------------------------------
static void publishTelemetry(float distanceCm, float fill, FillBand band) {
  char timestamp[24];
  formatIsoUtc(timestamp, sizeof(timestamp));
  char topic[96];
  snprintf(topic, sizeof(topic), "%s/%s/data", MQTT_TOPIC_PREFIX, BIN_ID);
  char messageId[64];
  snprintf(messageId, sizeof(messageId), "wokwi-%s-%lu", BIN_ID,
           static_cast<unsigned long>(++telemetrySequence));

  JsonDocument doc;
  doc["bin_id"] = BIN_ID;
  doc["distance_cm"] = distanceCm;
  doc["fill_percentage"] = fill;
  doc["status"] = bandStatus(band);
  doc["sensor_status"] = "OK";
  doc["timestamp"] = timestamp;
  doc["message_id"] = messageId;

  char payload[256];
  serializeJson(doc, payload, sizeof(payload));
  const bool published = publishMqtt(topic, payload);
  Serial.printf("[telemetry] %s %s fill=%.2f%s\n", published ? "published" : "FAILED", topic,
                fill, published ? "" : " (mqtt offline)");
}

// An invalid echo is published as a sensor-error event with null measurements,
// so it can never be interpreted as a full bin.
static void publishSensorError(const char *sensorStatus) {
  char timestamp[24];
  formatIsoUtc(timestamp, sizeof(timestamp));
  char topic[96];
  snprintf(topic, sizeof(topic), "%s/%s/data", MQTT_TOPIC_PREFIX, BIN_ID);
  char messageId[64];
  snprintf(messageId, sizeof(messageId), "wokwi-%s-%lu", BIN_ID,
           static_cast<unsigned long>(++telemetrySequence));

  JsonDocument doc;
  doc["bin_id"] = BIN_ID;
  doc["distance_cm"] = nullptr;
  doc["fill_percentage"] = nullptr;
  doc["status"] = "OFFLINE";
  doc["sensor_status"] = sensorStatus;
  doc["timestamp"] = timestamp;
  doc["message_id"] = messageId;

  char payload[256];
  serializeJson(doc, payload, sizeof(payload));
  const bool published = publishMqtt(topic, payload);
  Serial.printf("[telemetry] %s %s sensor_status=%s\n", published ? "published" : "FAILED",
                topic, sensorStatus);
}

static void publishBandAlert(FillBand band, float fill) {
#if DEVICE_ALERTS_ENABLED
  const char *alertType = bandAlertType(band);
  if (alertType == nullptr) return;
  char timestamp[24];
  formatIsoUtc(timestamp, sizeof(timestamp));
  char topic[96];
  snprintf(topic, sizeof(topic), "%s/%s/alert", MQTT_TOPIC_PREFIX, BIN_ID);
  char messageId[64];
  snprintf(messageId, sizeof(messageId), "wokwi-alert-%s-%lu", BIN_ID,
           static_cast<unsigned long>(++alertSequence));
  char message[160];
  snprintf(message, sizeof(message), "%s reached %s level at %.2f%% fill", BIN_ID, alertType, fill);

  JsonDocument doc;
  doc["bin_id"] = BIN_ID;
  doc["alert_type"] = alertType;
  doc["fill_percentage"] = fill;
  doc["message"] = message;
  doc["sensor_status"] = "OK";
  doc["timestamp"] = timestamp;
  doc["message_id"] = messageId;

  char payload[384];
  serializeJson(doc, payload, sizeof(payload));
  publishMqtt(topic, payload);
#endif
}

// --------------------------------------------------------------------------
// Arduino entry points
// --------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(200);
  pinMode(HC_SR04_TRIG_PIN, OUTPUT);
  pinMode(HC_SR04_ECHO_PIN, INPUT);
  digitalWrite(HC_SR04_TRIG_PIN, LOW);

  Serial.println();
  Serial.println(F("Smart Waste - Wokwi ESP32 + HC-SR04 virtual node"));
  Serial.printf("bin=%s depth=%.1fcm range=%.1f-%.1fcm\n", BIN_ID, BIN_DEPTH_CM, SENSOR_MIN_CM,
                SENSOR_MAX_CM);
  Serial.printf("mqtt=%s:%d topic=%s/%s/{data,alert}\n", MQTT_BROKER_HOST, MQTT_PORT,
                MQTT_TOPIC_PREFIX, BIN_ID);

  WiFi.mode(WIFI_STA);
  ensureWifi();
  mqttClient.setServer(MQTT_BROKER_HOST, MQTT_PORT);
  mqttClient.setKeepAlive(30);
  mqttClient.setSocketTimeout(5);
  mqttClient.setBufferSize(512);
  ensureNtpStarted();
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    ensureMqtt();
  } else {
    ensureWifi();
  }
  if (mqttClient.connected()) mqttClient.loop();

  if (!clockIsValid()) {
    if (!clockWarned && millis() - ntpStartedMs > NTP_SYNC_TIMEOUT_MS) {
      clockWarned = true;
      Serial.println(F("[time] NTP not synchronized yet; telemetry paused"));
    }
    delay(50);
    return;
  }

  if (millis() - lastPublishMs < PUBLISH_INTERVAL_MS) {
    delay(10);
    return;
  }
  lastPublishMs = millis();

  if (!mqttClient.connected()) {
    Serial.println(F("[telemetry] mqtt not connected; skipping publish"));
    return;
  }

  float distanceCm = 0.0f;
  if (!readMedianDistanceCm(distanceCm)) {
    publishSensorError("NO_ECHO");
    return;
  }
  if (distanceCm < SENSOR_MIN_CM || distanceCm > SENSOR_MAX_CM) {
    publishSensorError("OUT_OF_RANGE");
    return;
  }

  const float fill = calculateFillPercentage(distanceCm);
  const FillBand band = classifyFill(fill);
  publishTelemetry(distanceCm, fill, band);
  if (static_cast<int>(band) != lastAlertBand && band != BAND_NORMAL) {
    publishBandAlert(band, fill);
  }
  lastAlertBand = static_cast<int>(band);
}
