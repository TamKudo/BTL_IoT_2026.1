#include <assert.h>
#include <cmath>
#include <cstdint>
#include "sensor_protocol.h"

int main() {
  const uint8_t defaultRh[2] = {0x80, 0x00};
  const uint8_t defaultTemp[2] = {0x66, 0x66};
  assert(sensor_protocol::crc8(defaultRh) == 0xa2);
  assert(sensor_protocol::crc8(defaultTemp) == 0x93);

  uint8_t frame[10] = {0xaa, 0xc0, 0xd4, 0x04, 0x3a, 0x0a, 0xa1, 0x60, 0x1d, 0xab};
  float pm25 = -1, pm10 = -1;
  assert(sensor_protocol::decodeSdsFrame(frame, pm25, pm10));
  assert(std::fabs(pm25 - 123.6f) < 0.01f);
  assert(std::fabs(pm10 - 261.8f) < 0.01f);
  frame[8] ^= 1;
  assert(!sensor_protocol::decodeSdsFrame(frame, pm25, pm10));
  frame[8] ^= 1;
  frame[9] = 0;
  assert(!sensor_protocol::decodeSdsFrame(frame, pm25, pm10));
}
