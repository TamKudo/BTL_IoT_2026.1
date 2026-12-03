#include <Arduino.h>
#include <ArduinoJson.h>
#include <AsyncMqttClient.h>
#include <WiFi.h>
#include <Wire.h>
#include <cstring>
#include <sys/time.h>
#include <time.h>
#include "config.h"
#include "sensor_protocol.h"

// Bench firmware for SDS011 + SGP40 + SCD40. Contract v1 retains old flag names.
constexpr uint8_t kScdAddress = 0x62;
constexpr uint8_t kSgpAddress = 0x59;
constexpr uint32_t kPollIntervalMs = 1000;
constexpr uint32_t kStaleAfterMs = 15000;
AsyncMqttClient mqtt;
HardwareSerial sds(2);
String telemetryTopic, statusTopic, offlinePayload, clientId, bootId;
uint32_t seq = 0, lastPoll = 0, lastWifiAttempt = 0, lastMqttAttempt = 0;
uint32_t scdSampleAt = 0, sdsSampleAt = 0;
uint16_t co2 = 0, vocRaw = 0;
float pm25 = 0, pm10 = 0;
float temperature = 0, humidity = 0;
bool measuring = false, scdSeen = false, scdError = false, ntpStarted = false, configured = false;
bool sdsSeen = false, sdsError = false, sgpError = false;
uint32_t lastSgpScan = 0;
uint8_t sdsFrame[10];
uint8_t sdsLength = 0;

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
    valid &= sensor_protocol::crc8(bytes) == Wire.read();
    values[i] = (static_cast<uint16_t>(bytes[0]) << 8) | bytes[1];
  }
  return valid;
}

void pollSds() {
  while (sds.available()) {
    const uint8_t byte = sds.read();
    if (sdsLength == 0 && byte != 0xaa) continue;
    if (sdsLength == 1 && byte != 0xc0) {
      sdsLength = byte == 0xaa ? 1 : 0;
      continue;
    }
    sdsFrame[sdsLength++] = byte;
    if (sdsLength < sizeof(sdsFrame)) continue;
    sdsLength = 0;
    if (!sensor_protocol::decodeSdsFrame(sdsFrame, pm25, pm10)) {
      sdsError = true;
      Serial.println("SDS011 invalid frame/checksum");
      continue;
    }
    sdsSampleAt = millis();
    sdsSeen = true;
    sdsError = false;
    Serial.printf("SDS011 PM2.5=%.1f PM10=%.1f ug/m3\n", pm25, pm10);
  }
}

bool pollSgp(bool freshScd) {
  const uint16_t rh = freshScd ? static_cast<uint16_t>(humidity * 65535.0f / 100.0f) : 0x8000;
  const uint16_t temp = freshScd ? static_cast<uint16_t>((temperature + 45.0f) * 65535.0f / 175.0f) : 0x6666;
  Wire.beginTransmission(kSgpAddress);
  Wire.write(0x26); Wire.write(0x0f);
  for (uint16_t value : {rh, temp}) {
    uint8_t bytes[2] = {static_cast<uint8_t>(value >> 8), static_cast<uint8_t>(value)};
    Wire.write(bytes, 2);
    Wire.write(sensor_protocol::crc8(bytes));
  }
  if (Wire.endTransmission() != 0) return false;
  delay(30);
  if (Wire.requestFrom(kSgpAddress, static_cast<uint8_t>(3)) != 3) return false;
  uint8_t bytes[2] = {static_cast<uint8_t>(Wire.read()), static_cast<uint8_t>(Wire.read())};
  const uint8_t receivedCrc = Wire.read();
  if (sensor_protocol::crc8(bytes) != receivedCrc) return false;
  vocRaw = (static_cast<uint16_t>(bytes[0]) << 8) | bytes[1];
  Serial.printf("SGP40 VOC raw=%u\n", vocRaw);
  return true;
}

void scanI2c() {
  Serial.println("Scanning I2C SDA=21 SCL=22");
  bool found = false;
  for (uint8_t address = 1; address < 127; ++address) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf("I2C device found at 0x%02X\n", address);
      found = true;
    }
  }
  if (!found) Serial.println("No I2C devices found");
}

void scanSgpIfNeeded(uint32_t now) {
  if (!sgpError || now - lastSgpScan < 10000) return;
  lastSgpScan = now;
  Wire.beginTransmission(kSgpAddress);
  Serial.printf("SGP40 address 0x59 scan result=%u (0=ACK)\n", Wire.endTransmission());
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
  const bool freshSds = sdsSeen && !sdsError && now - sdsSampleAt < 5000;
  const char *scdFlag = scdError ? "error" : (!scdSeen ? "warming_up" : (fresh ? "ok" : "stale"));
  const char *sdsFlag = sdsError ? "error" : (!sdsSeen ? "warming_up" : (freshSds ? "ok" : "stale"));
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
  doc["pm1"] = nullptr;
  if (freshSds) { doc["pm25"] = pm25; doc["pm10"] = pm10; }
  else { doc["pm25"] = nullptr; doc["pm10"] = nullptr; }
  doc["particles_gt_03"] = nullptr; doc["particles_gt_05"] = nullptr;
  doc["particles_gt_10"] = nullptr; doc["particles_gt_25"] = nullptr;
  doc["particles_gt_50"] = nullptr; doc["particles_gt_100"] = nullptr;
  if (!sgpError) doc["voc_raw"] = vocRaw;
  else doc["voc_raw"] = nullptr;
  doc["nox_raw"] = nullptr;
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
  flags["pms5003"] = sdsFlag;  // Contract v1 name; physically SDS011.
  flags["sgp41"] = sgpError ? "error" : "ok";  // Contract v1 name; physically SGP40.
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
  delay(100);
  scanI2c();
  sds.begin(9600, SERIAL_8N1, PMS_RX, PMS_TX);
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
  WiFi.onEvent([](WiFiEvent_t event, WiFiEventInfo_t info) {
    if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
      Serial.printf("WiFi disconnected reason=%u\n", info.wifi_sta_disconnected.reason);
    }
  });
  WiFi.mode(WIFI_STA);
  const int networkCount = WiFi.scanNetworks();
  bool targetVisible = false;
  int targetRssi = 0;
  for (int i = 0; i < networkCount; ++i) {
    if (WiFi.SSID(i) == WIFI_SSID) {
      targetVisible = true;
      targetRssi = WiFi.RSSI(i);
      break;
    }
  }
  Serial.printf("WiFi scan networks=%d target_visible=%d target_rssi=%d\n",
                networkCount, targetVisible, targetRssi);
  WiFi.scanDelete();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.println("SDS011 + SGP40 + SCD40 MQTT v1 starting");
}

void loop() {
  uint32_t now = millis();
  pollSds();
  if (!configured) {
    if (now - lastPoll >= kPollIntervalMs) {
      lastPoll = now;
      pollScd();
      const uint32_t sampledAt = millis();
      sgpError = !pollSgp(scdSeen && !scdError && sampledAt - scdSampleAt < kStaleAfterMs);
      if (sgpError) Serial.println("SGP40 not responding at 0x59 or invalid CRC");
      scanSgpIfNeeded(sampledAt);
    }
    delay(1);
    return;
  }
  if (WiFi.status() != WL_CONNECTED) {
    ntpStarted = false;
    if (now - lastWifiAttempt >= 10000) {
      lastWifiAttempt = now;
      WiFi.reconnect();
      Serial.printf("WiFi reconnecting status=%d\n", WiFi.status());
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
    const uint32_t sampledAt = millis();
    sgpError = !pollSgp(scdSeen && !scdError && sampledAt - scdSampleAt < kStaleAfterMs);
    if (sgpError) Serial.println("SGP40 not responding at 0x59 or invalid CRC");
    scanSgpIfNeeded(sampledAt);
    publishTelemetry(millis());
  }
  delay(1);
}
