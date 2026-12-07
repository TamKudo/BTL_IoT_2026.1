#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <AsyncMqttClient.h>
#include <ArduinoJson.h>
#include <time.h>
#include "config.h"

AsyncMqttClient mqtt;
HardwareSerial pms(2);
String topic, statusTopic, boot;
uint32_t seq=0, lastTick=0, wifiAttempt=0, mqttAttempt=0;
uint32_t scdAt=0, pmsAt=0;
uint16_t pm[3], particles[6], co2=0;
float temperature=25, humidity=50;
uint8_t conditioning=0;
bool scdValid=false, pmsValid=false;

uint8_t crc(const uint8_t *p) {
  uint8_t c=0xff;
  for(int i=0;i<2;i++){c^=p[i];for(int j=0;j<8;j++)c=(c&0x80)?(c<<1)^0x31:c<<1;}
  return c;
}
bool command(uint8_t addr,uint16_t cmd,const uint16_t *args=nullptr,int count=0){
  Wire.beginTransmission(addr); Wire.write(cmd>>8); Wire.write(cmd&255);
  for(int i=0;i<count;i++){uint8_t b[2]={(uint8_t)(args[i]>>8),(uint8_t)args[i]};Wire.write(b,2);Wire.write(crc(b));}
  return Wire.endTransmission()==0;
}
bool readWords(uint8_t addr,uint16_t *out,int count){
  if(Wire.requestFrom(addr,(uint8_t)(3*count))!=3*count)return false;
  bool ok=true;
  for(int i=0;i<count;i++){uint8_t b[2];b[0]=Wire.read();b[1]=Wire.read();uint8_t c=Wire.read();ok &= crc(b)==c;out[i]=(b[0]<<8)|b[1];}
  return ok;
}
void pollPms(){
  static uint8_t frame[32];static int n=0;
  while(pms.available()){
    uint8_t b=pms.read();
    if(n==0 && b!=0x42)continue;
    if(n==1 && b!=0x4d){n=b==0x42?1:0;continue;}
    frame[n++]=b;
    if(n!=32)continue;
    n=0;uint16_t sum=0;for(int i=0;i<30;i++)sum+=frame[i];
    if(frame[2]!=0||frame[3]!=28||sum!=((frame[30]<<8)|frame[31]))continue;
    for(int i=0;i<3;i++)pm[i]=(frame[10+2*i]<<8)|frame[11+2*i];
    for(int i=0;i<6;i++)particles[i]=(frame[16+2*i]<<8)|frame[17+2*i];
    pmsAt=millis();pmsValid=true;
  }
}
void sample(){
  uint32_t now=millis();uint16_t words[3];
  if(command(0x62,0xe4b8)){delay(1);if(readWords(0x62,words,1)&&(words[0]&0x7ff)){
    if(command(0x62,0xec05)){delay(1);if(readWords(0x62,words,3)&&words[0]){
      co2=words[0];temperature=-45+175.0f*words[1]/65535;humidity=100.0f*words[2]/65535;scdAt=now;scdValid=true;
    }}
  }}
  bool freshScd=scdValid && now-scdAt<15000;
  uint16_t args[2]={static_cast<uint16_t>(freshScd ? humidity*65535/100 : 0x8000),
    static_cast<uint16_t>(freshScd ? (temperature+45)*65535/175 : 0x6666)};
  bool warming=conditioning<10;
  bool gasOk=command(0x59,warming?0x2612:0x2619,args,2);
  delay(50);
  gasOk=gasOk&&readWords(0x59,words,warming?1:2);
  if(warming)conditioning++;
  JsonDocument doc;
  doc["schema"]=1;doc["home_id"]=HOME_ID;doc["node_id"]=NODE_ID;doc["room_id"]=ROOM_ID;
  doc["boot_id"]=boot;doc["seq"]=seq++;doc["uptime_ms"]=now;
  time_t t=time(nullptr);if(t>1700000000)doc["ts"]=(int64_t)t;else doc["ts"]=nullptr;
  doc["ntp_synced"]=t>1700000000;
  if(pmsValid && now-pmsAt<5000){
    doc["pm1"]=pm[0];doc["pm25"]=pm[1];doc["pm10"]=pm[2];
    auto a=doc["particles_per_0_1l"].to<JsonArray>();for(auto x:particles)a.add(x);
  }
  if(freshScd){doc["co2"]=co2;doc["temperature"]=temperature;doc["humidity"]=humidity;doc["scd_age_ms"]=now-scdAt;}
  if(gasOk){doc["voc_raw"]=words[0];if(!warming)doc["nox_raw"]=words[1];}
  doc["sgp_conditioning"]=warming;
  doc["pms_valid"]=pmsValid&&now-pmsAt<5000;doc["scd_valid"]=freshScd;doc["sgp_valid"]=gasOk;
  String payload;serializeJson(doc,payload);
  Serial.println(payload);
  if(mqtt.connected())mqtt.publish(topic.c_str(),1,false,payload.c_str());
}
void setup(){
  Serial.begin(115200);Wire.begin(21,22);Wire.setTimeOut(100);
  pms.begin(9600,SERIAL_8N1,PMS_RX,PMS_TX);
  boot=String((uint32_t)esp_random(),HEX);
  topic=String("indoor/")+HOME_ID+"/"+NODE_ID+"/telemetry";
  statusTopic=String("indoor/")+HOME_ID+"/"+NODE_ID+"/status";
  mqtt.setServer(MQTT_HOST,MQTT_PORT);
  mqtt.setClientId((String(HOME_ID)+"-"+NODE_ID).c_str());
  mqtt.setWill(statusTopic.c_str(),1,true,"offline");
  mqtt.onConnect([](bool){mqtt.publish(statusTopic.c_str(),1,true,"online");});
  WiFi.mode(WIFI_STA);WiFi.begin(WIFI_SSID,WIFI_PASSWORD);
  configTime(0,0,"pool.ntp.org","time.google.com");
  command(0x62,0x3f86);delay(500);command(0x62,0x21b1);
}
void loop(){
  pollPms();uint32_t now=millis();
  if(WiFi.status()!=WL_CONNECTED){if(now-wifiAttempt>10000){wifiAttempt=now;WiFi.reconnect();}}
  else if(!mqtt.connected()&&now-mqttAttempt>5000){mqttAttempt=now;mqtt.connect();}
  if(now-lastTick>=1000){lastTick=now;sample();}
  delay(1);
}
