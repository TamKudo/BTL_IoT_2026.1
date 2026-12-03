#include <Arduino.h>
#include <ArduinoJson.h>
#include <AsyncMqttClient.h>
#include <WiFi.h>
#include <Wire.h>
#include <cstring>
#include <sys/time.h>
#include <time.h>
#include "config.h"

// SCD40-only bench firmware. The v1 contract calls this sensor "scd40".
constexpr uint8_t kScdAddress = 0x62;
constexpr uint32_t kPollIntervalMs = 1000;
constexpr uint32_t kStaleAfterMs = 15000;
AsyncMqttClient mqtt;
String telemetryTopic, statusTopic, offlinePayload, clientId, bootId;
uint32_t seq = 0, lastPoll = 0, lastWifiAttempt = 0, lastMqttAttempt = 0;
uint32_t scdSampleAt = 0;
uint16_t co2 = 0;
float temperature = 0, humidity = 0;
bool measuring = false, scdSeen = false, scdError = false, ntpStarted = false, configured = false;

uint8_t crc8(const uint8_t *bytes) {
  uint8_t crc = 0xff;
  for (uint8_t i = 0; i < 2; ++i) {
    crc ^= bytes[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x80) ? (crc << 1) ^ 0x31 : crc << 1;
    }
  }
  return crc;
}

bool command(uint16_t value) {
  Wire.beginTransmission(kScdAddress);
  Wire.write(value >> 8);
  Wire.write(value & 0xff);
  return Wire.endTransmission() == 0;
}

bool readWords(uint16_t *values, uint8_t count) {
  if (Wire.requestFrom(kScdAddress, static_cast<uint8_t>(count * 3)) != count * 3) return false;
  bool valid = true;
  for (uint8_t i = 0; i < count; ++i) {
    uint8_t bytes[2] = {static_cast<uint8_t>(Wire.read()), static_cast<uint8_t>(Wire.read())};
    valid &= crc8(bytes) == Wire.read();
    values[i] = (static_cast<uint16_t>(bytes[0]) << 8) | bytes[1];
  }
  return valid;
}

bool clockSynced() { return time(nullptr) > 1700000000; }

String utcAt(int64_t millisUtc) {
  time_t seconds = millisUtc / 1000;
  struct tm utc;
  gmtime_r(&seconds, &utc);
  char text[25];
  strftime(text, sizeof(text), "%Y-%m-%dT%H:%M:%S", &utc);
  char result[30];
  snprintf(result, sizeof(result), "%s.%03dZ", text, static_cast<int>(millisUtc % 1000));
  return String(result);
}

void pollScd() {
  uint16_t values[3];
  if (!measuring) {
    command(0x3f86);  // Stop a measurement left running by an ESP32-only reset.
    delay(500);
    measuring = command(0x21b1);
    scdError = !measuring;
    Serial.println(measuring ? "SCD40 measurement started" : "SCD40 not responding at 0x62");
    return;
  }
  if (!command(0xe4b8)) { measuring = false; scdError = true; return; }
  delay(2);
  if (!readWords(values, 1)) { scdError = true; return; }
  if (!(values[0] & 0x07ff)) return;
  if (!command(0xec05)) { scdError = true; return; }
  delay(2);
  if (!readWords(values, 3) || values[0] == 0) { scdError = true; return; }
  co2 = values[0];
  temperature = -45.0f + 175.0f * values[1] / 65535.0f;
  humidity = 100.0f * values[2] / 65535.0f;
  scdSampleAt = millis();
  scdSeen = true;
  scdError = false;
  Serial.printf("SCD40 CO2=%u ppm T=%.2f C RH=%.2f %%\n", co2, temperature, humidity);
}

void publishStatus(bool online) {
  JsonDocument doc;
  doc["schema_version"] = "1.0";
  doc["home_id"] = HOME_ID;
  doc["node_id"] = NODE_ID;
  doc["boot_id"] = bootId;
  doc["online"] = online;
  String body;
  serializeJson(doc, body);
  if (mqtt.connected()) mqtt.publish(statusTopic.c_str(), 1, true, body.c_str());
}

void publishTelemetry(uint32_t now) {
  if (!mqtt.connected()) return;
  const bool synced = clockSynced();
  const bool fresh = scdSeen && !scdError && now - scdSampleAt < kStaleAfterMs;
  const char *scdFlag = scdError ? "error" : (!scdSeen ? "warming_up" : (fresh ? "ok" : "stale"));
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  int64_t nowUtcMs = static_cast<int64_t>(tv.tv_sec) * 1000 + tv.tv_usec / 1000;
  JsonDocument doc;
  doc["schema_version"] = "1.0";
  doc["home_id"] = HOME_ID;
  doc["room_id"] = ROOM_ID;
  doc["node_id"] = NODE_ID;
  doc["boot_id"] = bootId;
  doc["seq"] = seq;
  doc["uptime_ms"] = now;
  doc["time_synced"] = synced;
  if (synced) doc["timestamp"] = utcAt(nowUtcMs);
  else doc["timestamp"] = nullptr;
  doc["pm1"] = nullptr; doc["pm25"] = nullptr; doc["pm10"] = nullptr;
  doc["particles_gt_03"] = nullptr; doc["particles_gt_05"] = nullptr;
  doc["particles_gt_10"] = nullptr; doc["particles_gt_25"] = nullptr;
  doc["particles_gt_50"] = nullptr; doc["particles_gt_100"] = nullptr;
  doc["voc_raw"] = nullptr; doc["nox_raw"] = nullptr;
  if (fresh) {
    doc["co2"] = co2;
    doc["temperature"] = temperature;
    doc["humidity"] = humidity;
  } else {
    doc["co2"] = nullptr; doc["temperature"] = nullptr; doc["humidity"] = nullptr;
  }
  if (fresh && synced) doc["scd40_sample_at"] = utcAt(nowUtcMs - (now - scdSampleAt));
  else doc["scd40_sample_at"] = nullptr;
  JsonObject flags = doc["sensor_flags"].to<JsonObject>();
  flags["pms5003"] = "error";
  flags["sgp41"] = "error";
  flags["scd40"] = scdFlag;
  String body;
  serializeJson(doc, body);
  uint16_t packetId = mqtt.publish(telemetryTopic.c_str(), 1, false, body.c_str());
  if (packetId == 0) { Serial.println("MQTT publish failed"); return; }
  Serial.printf("MQTT seq=%lu scd=%s ntp=%d\n", static_cast<unsigned long>(seq), scdFlag, synced);
  ++seq;
}

void setup() {
  Serial.begin(115200);
  Wire.begin(21, 22);
  Wire.setClock(100000);
  Wire.setTimeOut(100);
  bootId = "B" + String(static_cast<uint32_t>(esp_random()), HEX);
  telemetryTopic = String("iot/v1/") + HOME_ID + "/" + NODE_ID + "/telemetry";
  statusTopic = String("iot/v1/") + HOME_ID + "/" + NODE_ID + "/status";
  clientId = String(HOME_ID) + "-" + NODE_ID + "-" + bootId;
  JsonDocument offline;
  offline["schema_version"] = "1.0";
  offline["home_id"] = HOME_ID;
  offline["node_id"] = NODE_ID;
  offline["boot_id"] = bootId;
  offline["online"] = false;
  serializeJson(offline, offlinePayload);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setClientId(clientId.c_str());
#if defined(MQTT_USERNAME) && defined(MQTT_PASSWORD)
  if (strlen(MQTT_USERNAME)) mqtt.setCredentials(MQTT_USERNAME, MQTT_PASSWORD);
#endif
  mqtt.setWill(statusTopic.c_str(), 1, true, offlinePayload.c_str());
  mqtt.onConnect([](bool) { Serial.println("MQTT connected"); publishStatus(true); });
  mqtt.onDisconnect([](AsyncMqttClientDisconnectReason) { Serial.println("MQTT disconnected"); });
  configured = strcmp(WIFI_SSID, "YOUR_WIFI") != 0 &&
               strcmp(WIFI_PASSWORD, "YOUR_PASSWORD") != 0 &&
               strcmp(MQTT_HOST, "192.168.1.10") != 0;
  if (!configured) {
    Serial.println("Set WIFI_SSID, WIFI_PASSWORD and MQTT_HOST in ignored src/config.h");
    return;
  }
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.println("SCD40 MQTT v1 starting; SDA=21 SCL=22");
}

void loop() {
  uint32_t now = millis();
  if (!configured) {
    if (now - lastPoll >= kPollIntervalMs) { lastPoll = now; pollScd(); }
    delay(1);
    return;
  }
  if (WiFi.status() != WL_CONNECTED) {
    ntpStarted = false;
    if (now - lastWifiAttempt >= 10000) {
      lastWifiAttempt = now;
      WiFi.reconnect();
      Serial.println("WiFi reconnecting");
    }
  } else {
    if (!ntpStarted) {
      configTime(0, 0, "pool.ntp.org", "time.google.com");
      ntpStarted = true;
      Serial.print("WiFi connected, IP="); Serial.println(WiFi.localIP());
    }
    if (!mqtt.connected() && now - lastMqttAttempt >= 5000) {
      lastMqttAttempt = now;
      mqtt.connect();
      Serial.println("MQTT connecting");
    }
  }
  if (now - lastPoll >= kPollIntervalMs) {
    lastPoll = now;
    pollScd();
    publishTelemetry(now);
  }
  delay(1);
}
