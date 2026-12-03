#include <Arduino.h>
#include <Wire.h>
#include "sensor_protocol.h"

constexpr uint8_t kAddress = 0x59;
uint32_t lastPoll = 0;

uint8_t probe() {
  Wire.beginTransmission(kAddress);
  return Wire.endTransmission();
}

void measure() {
  const uint8_t rh[2] = {0x80, 0x00};
  const uint8_t temp[2] = {0x66, 0x66};
  Serial.printf("SGP40 0x59 probe=%u (0=ACK)\n", probe());
  Wire.beginTransmission(kAddress);
  Wire.write(0x26);
  Wire.write(0x0f);
  Wire.write(rh, 2);
  Wire.write(sensor_protocol::crc8(rh));
  Wire.write(temp, 2);
  Wire.write(sensor_protocol::crc8(temp));
  const uint8_t sent = Wire.endTransmission();
  Serial.printf("SGP40 command 0x260F result=%u (0=ACK)\n", sent);
  if (sent != 0) return;
  delay(35);
  const uint8_t count = Wire.requestFrom(kAddress, static_cast<uint8_t>(3));
  Serial.printf("SGP40 response bytes=%u\n", count);
  if (count != 3) return;
  const uint8_t raw[2] = {static_cast<uint8_t>(Wire.read()),
                          static_cast<uint8_t>(Wire.read())};
  const uint8_t receivedCrc = Wire.read();
  Serial.printf("SGP40 VOC raw=%u CRC=%s\n",
                (static_cast<uint16_t>(raw[0]) << 8) | raw[1],
                receivedCrc == sensor_protocol::crc8(raw) ? "OK" : "BAD");
}

void setup() {
  Serial.begin(115200);
  Wire.begin(21, 22);
  Wire.setClock(100000);
  Wire.setTimeOut(100);
  delay(100);
  Serial.println("SGP40 isolated test SDA=21 SCL=22");
}

void loop() {
  const uint32_t now = millis();
  if (now - lastPoll < 1000) return;
  lastPoll = now;
  measure();
}
