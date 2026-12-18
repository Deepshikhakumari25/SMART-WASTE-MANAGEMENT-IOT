// Copy this file to include/config.h and replace every placeholder with the
// values for your device / local network.
//
//   firmware/esp32/include/config.h is gitignored and MUST NOT be committed:
//   it holds Wi-Fi credentials and per-device settings.
//
// The device publishes the same MQTT wire format as the simulator
// (see docs/api/api_reference.md and backend/app/schemas/telemetry.py).

#pragma once

// ---------------- Wi-Fi ----------------
#define WIFI_SSID "replace-with-your-2.4ghz-ssid"
#define WIFI_PASSWORD "replace-with-your-wifi-password"
#define WIFI_CONNECT_TIMEOUT_MS 15000

// ---------------- MQTT broker ----------------
// Use the LAN IP / hostname of the machine running Mosquitto, e.g. "192.168.1.20".
// The default docker-compose broker only listens on 127.0.0.1 and would need
// authenticated exposure before a device on the LAN can reach it.
#define MQTT_BROKER_HOST "192.168.1.20"
#define MQTT_PORT 1883
#define MQTT_CLIENT_ID "smartwaste-esp32-bin001"
// Leave blank for the anonymous local development broker.
#define MQTT_USERNAME ""
#define MQTT_PASSWORD ""
#define MQTT_TOPIC_PREFIX "smartwaste/bin"

// ---------------- Bin identity & geometry ----------------
// Must match a bin registered in the backend (POST /api/bins).
// The device does not register itself and the backend does not auto-create bins.
#define BIN_ID "BIN001"
#define BIN_DEPTH_CM 40.0f
#define SENSOR_MIN_CM 2.0f
// Keep equal to the backend's sensor_max_cm for this bin (default: min(400, depth + 5)).
#define SENSOR_MAX_CM 45.0f

// ---------------- HC-SR04 pins / sampling ----------------
#define HC_SR04_TRIG_PIN 5
#define HC_SR04_ECHO_PIN 18
// Minimum 60 ms between trigger pulses so previous echoes die out.
#define HC_SR04_SAMPLE_DELAY_MS 60
// Number of valid echoes kept for the median filter.
#define HC_SR04_SAMPLE_COUNT 5
// pulseIn timeout: ~30 ms corresponds to > 5 m round trip.
#define HC_SR04_ECHO_TIMEOUT_US 30000UL

// ---------------- Status LEDs / buzzer ----------------
// Set LED_ON_LEVEL / BUZZER_ON_LEVEL to LOW if your board uses active-low parts.
#define STATUS_LED_GREEN_PIN 25
#define STATUS_LED_YELLOW_PIN 26
#define STATUS_LED_RED_PIN 27
#define BUZZER_PIN 14
#define LED_ON_LEVEL HIGH
#define BUZZER_ON_LEVEL HIGH

// ---------------- Optional DHT temperature / humidity ----------------
#define ENABLE_DHT 0
#define DHT_PIN 4
#define DHT_TYPE DHT22  // DHT11, DHT22 or DHT21

// ---------------- Timing ----------------
// Telemetry publish period in milliseconds (backend offline timeout defaults to 30 s).
#define PUBLISH_INTERVAL_MS 5000UL
// Device alerts to smartwaste/bin/{bin_id}/alert are advisory only.
#define DEVICE_ALERTS_ENABLED 1

// ---------------- NTP ----------------
#define NTP_SERVER_1 "pool.ntp.org"
#define NTP_SERVER_2 "time.nist.gov"
