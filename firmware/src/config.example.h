#pragma once
#define WIFI_SSID "YOUR_WIFI"
#define WIFI_PASSWORD "YOUR_PASSWORD"
#define MQTT_HOST "192.168.1.10"
#define MQTT_PORT 1883
#define MQTT_USERNAME ""
#define MQTT_PASSWORD ""
#define HOME_ID "H01"
#define NODE_ID "N01"
#define ROOM_ID "R01"
// ESP32 DevKit: SCD40 + SGP40 SDA 21, SCL 22; SDS011 TX -> ESP32 RX16
// through a 5V-to-3.3V level shifter or verified <=3.3V interface.
#define PMS_RX 16
#define PMS_TX 17
