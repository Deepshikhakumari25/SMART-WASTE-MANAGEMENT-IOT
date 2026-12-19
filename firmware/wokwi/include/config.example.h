// Optional local overrides for the Wokwi ESP32 + HC-SR04 sketch.
//
// The sketch already has safe defaults for Wokwi, so you only need this file
// when you want to change something. Copy it to include/config.h:
//
//   firmware/wokwi/include/config.h is gitignored - never commit credentials.
//
// The default Wi-Fi network is Wokwi's virtual "Wokwi-GUEST" (no password), so
// no private Wi-Fi credentials are needed for the simulation.

#pragma once

// ---------------- Wi-Fi (Wokwi virtual network) ----------------
// #define WIFI_SSID "Wokwi-GUEST"
// #define WIFI_PASSWORD ""
// #define WIFI_CHANNEL 6

// ---------------- MQTT broker ----------------
// Free path (Wokwi public gateway): a public broker on the internet.
// Paid path: the Wokwi Private IoT Gateway + a broker on this computer.
//   #define MQTT_BROKER_HOST "host.wokwi.internal"
//   #define MQTT_PORT 1883
// #define MQTT_BROKER_HOST "broker.hivemq.com"
// #define MQTT_PORT 1883
// #define MQTT_CLIENT_ID "smartwaste-wokwi-bin001"
// #define MQTT_USERNAME ""
// #define MQTT_PASSWORD ""
// #define MQTT_TOPIC_PREFIX "smartwaste/bin"

// ---------------- Bin identity & geometry ----------------
// Must match a bin registered in the backend (POST /api/bins).
// #define BIN_ID "BIN001"
// #define BIN_DEPTH_CM 40.0f
// #define SENSOR_MIN_CM 2.0f
// #define SENSOR_MAX_CM 45.0f

// ---------------- HC-SR04 pins / sampling ----------------
// #define HC_SR04_TRIG_PIN 5
// #define HC_SR04_ECHO_PIN 18
// #define HC_SR04_SAMPLE_COUNT 5
// #define HC_SR04_SAMPLE_DELAY_MS 60
// #define HC_SR04_ECHO_TIMEOUT_US 30000UL

// ---------------- Timing ----------------
// #define PUBLISH_INTERVAL_MS 5000UL
// #define DEVICE_ALERTS_ENABLED 1
// #define NTP_SERVER_1 "pool.ntp.org"
// #define NTP_SERVER_2 "time.nist.gov"
