#include <Arduino.h>
#include <Wire.h>

// ESP32 DevKit + SCD40: 3V3->VCC, GND->GND, GPIO21->SDA, GPIO22->SCL.
constexpr uint8_t kAddress = 0x62;
constexpr uint8_t kSda = 21;
constexpr uint8_t kScl = 22;
constexpr uint32_t kPollMs = 1000;
uint32_t lastPoll = 0;
bool measuring = false;

bool scanI2c() {
  bool found = false;
  Serial.println("Scanning I2C bus on SDA=21, SCL=22...");
  for (uint8_t address = 1; address < 127; ++address) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf("I2C device found at 0x%02X\n", address);
      found = true;
    }
  }
  if (!found) Serial.println("No I2C devices found.");
  return found;
}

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

bool sendCommand(uint16_t command) {
  Wire.beginTransmission(kAddress);
  Wire.write(command >> 8);
  Wire.write(command & 0xff);
  return Wire.endTransmission() == 0;
}

bool readWords(uint16_t *values, uint8_t count) {
  if (Wire.requestFrom(kAddress, static_cast<uint8_t>(count * 3)) != count * 3) {
    return false;
  }
  bool valid = true;
  for (uint8_t i = 0; i < count; ++i) {
    uint8_t bytes[2] = {static_cast<uint8_t>(Wire.read()),
                        static_cast<uint8_t>(Wire.read())};
    uint8_t receivedCrc = Wire.read();
    valid &= crc8(bytes) == receivedCrc;
    values[i] = (static_cast<uint16_t>(bytes[0]) << 8) | bytes[1];
  }
  return valid;
}

void startMeasurement() {
  if (!sendCommand(0x21b1)) {
    Serial.println("ERROR: SCD40 not responding at 0x62.");
    return;
  }
  measuring = true;
  Serial.println("SCD40 started. First measurement takes about 5 seconds.");
}

void setup() {
  Serial.begin(115200);
  Wire.begin(kSda, kScl);
  Wire.setClock(100000);
  Wire.setTimeOut(100);
  delay(100);
  Serial.println("ESP32 + SCD40 | SDA=21 SCL=22 | address=0x62");
  scanI2c();
  // Stop a previous periodic measurement after an ESP32-only reset.
  sendCommand(0x3f86);
  delay(500);
  startMeasurement();
}

void loop() {
  uint32_t now = millis();
  if (now - lastPoll < kPollMs) return;
  lastPoll = now;
  if (!measuring) {
    static uint32_t lastScan = 0;
    if (now - lastScan >= 5000) {
      lastScan = now;
      scanI2c();
    }
    startMeasurement();
    return;
  }

  uint16_t values[3];
  if (!sendCommand(0xe4b8)) {
    measuring = false;
    Serial.println("ERROR: SCD40 disconnected; retrying.");
    return;
  }
  delay(2);
  if (!readWords(values, 1)) {
    Serial.println("ERROR: data-ready read or CRC failed.");
    return;
  }
  if (!(values[0] & 0x07ff)) return;

  if (!sendCommand(0xec05)) {
    Serial.println("ERROR: measurement command failed.");
    return;
  }
  delay(2);
  if (!readWords(values, 3)) {
    Serial.println("ERROR: measurement read or CRC failed.");
    return;
  }
  if (values[0] == 0) {
    Serial.println("ERROR: invalid CO2 reading.");
    return;
  }
  Serial.printf("CO2: %u ppm | Temperature: %.2f C | Humidity: %.2f %%\n",
                values[0], -45.0f + 175.0f * values[1] / 65535.0f,
                100.0f * values[2] / 65535.0f);
}
