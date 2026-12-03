// BTL_IoT: ESP32 + SCD4x I2C demonstration.
// Wokwi uses a custom SIMULATED sensor, not real air measurements.
#include <Wire.h>
const uint8_t ADDRESS = 0x62;
uint8_t crc8(const uint8_t *p) {
  uint8_t c = 0xff;
  for (int i=0;i<2;i++) { c ^= p[i]; for(int b=0;b<8;b++) c=(c&0x80)?(c<<1)^0x31:c<<1; }
  return c;
}
bool command(uint16_t cmd) {
  Wire.beginTransmission(ADDRESS);
  Wire.write(cmd>>8); Wire.write(cmd&255);
  return Wire.endTransmission()==0;
}
bool words(uint16_t *out, uint8_t n) {
  if(Wire.requestFrom(ADDRESS, uint8_t(n*3))!=n*3) return false;
  bool ok=true;
  for(int i=0;i<n;i++) {
    uint8_t p[2]; p[0]=Wire.read(); p[1]=Wire.read();
    uint8_t check=Wire.read();
    if(crc8(p)!=check) ok=false;
    out[i]=(uint16_t(p[0])<<8)|p[1];
  }
  return ok;
}
void setup() {
  Serial.begin(115200);
  Wire.begin(21,22); Wire.setClock(100000);
  delay(100);
  Serial.println("BTL_IoT | ESP32 + SCD4x | WOKWI SIMULATION");
  Serial.println("SDA=21 SCL=22 VCC=3V3 GND=GND");
  bool found=false;
  for(uint8_t a=1;a<127;a++) {
    Wire.beginTransmission(a);
    if(Wire.endTransmission()==0) {
      Serial.printf("I2C found: 0x%02X\n",a);
      if(a==ADDRESS) found=true;
    }
  }
  if(!found) { Serial.println("ERROR: missing 0x62. Check SDA/SCL wiring."); return; }
  command(0x3f86); delay(500);
  if(command(0x21b1)) Serial.println("Measurement started. First sample in about 5 seconds.");
}
void loop() {
  delay(1000);
  uint16_t value[3];
  if(!command(0xe4b8)) { Serial.println("ERROR: sensor not responding"); return; }
  delay(1);
  if(!words(value,1)) { Serial.println("ERROR: status CRC/read"); return; }
  if(!(value[0]&0x7ff)) return;
  if(!command(0xec05)) return;
  delay(1);
  if(!words(value,3)) { Serial.println("ERROR: measurement CRC/read"); return; }
  Serial.printf("CO2: %u ppm | Temperature: %.2f C | Humidity: %.2f %%\n",
    value[0], -45+175.0*value[1]/65535, 100.0*value[2]/65535);
}
