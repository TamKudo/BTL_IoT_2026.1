// Teaching model: subset of SCD4x commands, synthetic values, 5 s cadence.
// Does not model power integrity, calibration, accuracy, or gas physics.
#include "wokwi-api.h"
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
typedef struct {
  uint32_t co2,temp,rh,fault;
  uint8_t input[2], output[9], received, pos, length;
  bool running;
  uint64_t due;
} state_t;
uint8_t crc8(uint8_t *p) {
  uint8_t c=255;
  for(int i=0;i<2;i++){c^=p[i];for(int b=0;b<8;b++)c=(c&128)?(c<<1)^0x31:c<<1;}
  return c;
}
void word(state_t *s, int offset, uint16_t value) {
  s->output[offset]=value>>8; s->output[offset+1]=value;
  s->output[offset+2]=crc8(s->output+offset);
}
bool ready(state_t *s) { return s->running && get_sim_nanos()>=s->due; }
bool connect_cb(void *data,uint32_t address,bool read) {
  state_t *s=data;
  if(read) { s->pos=0; return s->length>0; }
  s->received=0; return true;
}
bool write_cb(void *data,uint8_t value) {
  state_t *s=data;
  if(s->received>=2) return false;
  s->input[s->received++]=value;
  if(s->received<2) return true;
  uint16_t cmd=(s->input[0]<<8)|s->input[1];
  s->length=0;
  if(cmd==0x21b1) { s->running=true; s->due=get_sim_nanos()+5000000000ULL; }
  else if(cmd==0x3f86) { s->running=false; }
  else if(cmd==0xe4b8) { word(s,0,ready(s)?1:0); s->length=3; }
  else if(cmd==0xec05 && ready(s)) {
    word(s,0,attr_read(s->co2));
    word(s,3,(uint16_t)((attr_read_float(s->temp)+45)*65535/175));
    word(s,6,(uint16_t)(attr_read_float(s->rh)*65535/100));
    if(attr_read(s->fault)) s->output[2]^=1;
    s->length=9; s->due=get_sim_nanos()+5000000000ULL;
  } else return false;
  return true;
}
uint8_t read_cb(void *data) {
  state_t *s=data;
  return s->pos<s->length?s->output[s->pos++]:0xff;
}
void chip_init() {
  state_t *s=calloc(1,sizeof(state_t));
  s->co2=attr_init("co2",650); s->temp=attr_init_float("temperature",27);
  s->rh=attr_init_float("humidity",60); s->fault=attr_init("crcFault",0);
  pin_init("VCC",INPUT); pin_init("GND",INPUT);
  const i2c_config_t config={.address=0x62,
    .scl=pin_init("SCL",INPUT_PULLUP),.sda=pin_init("SDA",INPUT_PULLUP),
    .connect=connect_cb,.read=read_cb,.write=write_cb,.user_data=s};
  i2c_init(&config);
}
