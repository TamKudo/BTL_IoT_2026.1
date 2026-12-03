#pragma once

#include <stdint.h>

namespace sensor_protocol {

inline uint8_t crc8(const uint8_t *bytes) {
  uint8_t crc = 0xff;
  for (uint8_t i = 0; i < 2; ++i) {
    crc ^= bytes[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x80) ? (crc << 1) ^ 0x31 : crc << 1;
    }
  }
  return crc;
}

inline bool decodeSdsFrame(const uint8_t *frame, float &pm25, float &pm10) {
  if (frame[0] != 0xaa || frame[1] != 0xc0 || frame[9] != 0xab) return false;
  uint8_t checksum = 0;
  for (uint8_t i = 2; i <= 7; ++i) checksum += frame[i];
  if (checksum != frame[8]) return false;
  pm25 = (frame[2] | (static_cast<uint16_t>(frame[3]) << 8)) / 10.0f;
  pm10 = (frame[4] | (static_cast<uint16_t>(frame[5]) << 8)) / 10.0f;
  return true;
}

}  // namespace sensor_protocol
