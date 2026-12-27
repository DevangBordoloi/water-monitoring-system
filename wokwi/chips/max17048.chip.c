#include "wokwi-api.h"
#include <stdbool.h>
#include <stdint.h>

#define MAX17048_ADDR        0x36U
#define MAX17048_REG_VCELL   0x02U
#define MAX17048_REG_SOC     0x04U
#define MAX17048_REG_MODE    0x06U
#define MAX17048_REG_VERSION 0x08U
#define MAX17048_REG_CONFIG  0x0CU
#define MAX17048_MAX_INST    4U

typedef struct {
  uint32_t volts_attr;
  uint32_t soc_attr;
  uint32_t fault_attr;

  uint16_t mode_reg;
  uint16_t version_reg;
  uint16_t config_reg;

  uint8_t reg_ptr;
  uint8_t write_idx;
  uint8_t write_msb;
  uint8_t read_idx;
  uint8_t read_buf[2];
} max17048_state_t;

static max17048_state_t g_instances[MAX17048_MAX_INST];
static uint32_t g_instance_count = 0U;

static uint16_t compute_vcell_reg(const max17048_state_t *s) {
  float volts = attr_read_float(s->volts_attr);
  if (volts < 0.0f) {
    volts = 0.0f;
  }
  if (volts > 5.119f) {
    volts = 5.119f;
  }
  /* 78.125 uV / LSB -> divide by 0.000078125f = multiply by 12800.0f */
  float scaled = volts * 12800.0f + 0.5f;
  if (scaled >= 65535.0f) {
    return 0xFFFFU;
  }
  return (uint16_t)scaled;
}

static uint16_t compute_soc_reg(const max17048_state_t *s) {
  float soc = attr_read_float(s->soc_attr);
  if (soc < 0.0f) {
    soc = 0.0f;
  }
  if (soc > 100.0f) {
    soc = 100.0f;
  }
  /* 1/256 % per LSB */
  float scaled = soc * 256.0f + 0.5f;
  if (scaled >= 65535.0f) {
    return 0xFFFFU;
  }
  return (uint16_t)scaled;
}

static uint16_t read_register_word(const max17048_state_t *s, uint8_t reg) {
  switch (reg) {
    case MAX17048_REG_VCELL:
      return compute_vcell_reg(s);
    case MAX17048_REG_SOC:
      return compute_soc_reg(s);
    case MAX17048_REG_MODE:
      return s->mode_reg;
    case MAX17048_REG_VERSION:
      return s->version_reg;
    case MAX17048_REG_CONFIG:
      return s->config_reg;
    default:
      return 0x0000U;
  }
}

static bool on_i2c_connect(void *user_data, uint32_t address, bool read) {
  max17048_state_t *s = (max17048_state_t *)user_data;
  if (address != MAX17048_ADDR) {
    return false;
  }
  if (attr_read(s->fault_attr) != 0U) {
    return false;
  }

  if (read) {
    uint16_t val = read_register_word(s, s->reg_ptr);
    s->read_buf[0] = (uint8_t)((val >> 8) & 0xFFU);
    s->read_buf[1] = (uint8_t)(val & 0xFFU);
    s->read_idx = 0U;
  } else {
    s->write_idx = 0U;
  }
  return true;
}

static uint8_t on_i2c_read(void *user_data) {
  max17048_state_t *s = (max17048_state_t *)user_data;
  if (s->read_idx < 2U) {
    return s->read_buf[s->read_idx++];
  }
  return 0xFFU;
}

static bool on_i2c_write(void *user_data, uint8_t data) {
  max17048_state_t *s = (max17048_state_t *)user_data;
  if (attr_read(s->fault_attr) != 0U) {
    return false;
  }

  if (s->write_idx == 0U) {
    s->reg_ptr = data;
    s->write_idx = 1U;
  } else if (s->write_idx == 1U) {
    s->write_msb = data;
    s->write_idx = 2U;
  } else if (s->write_idx == 2U) {
    uint16_t word = (uint16_t)(((uint16_t)s->write_msb << 8) | data);
    if (s->reg_ptr == MAX17048_REG_MODE) {
      s->mode_reg = word;
    } else if (s->reg_ptr == MAX17048_REG_CONFIG) {
      s->config_reg = word;
    }
    s->write_idx = 3U;
  }
  return true;
}

static void on_i2c_disconnect(void *user_data) {
  (void)user_data;
}

void chip_init(void) {
  if (g_instance_count >= MAX17048_MAX_INST) {
    return;
  }
  max17048_state_t *s = &g_instances[g_instance_count++];

  s->volts_attr = attr_init_float("batteryVolts", 3.95f);
  s->soc_attr = attr_init_float("batterySoc", 82.0f);
  s->fault_attr = attr_init("i2cFault", 0U);

  s->mode_reg = 0x0000U;
  s->version_reg = 0x0012U;
  s->config_reg = 0x971CU;
  s->reg_ptr = MAX17048_REG_VCELL;
  s->write_idx = 0U;
  s->write_msb = 0U;
  s->read_idx = 0U;
  s->read_buf[0] = 0U;
  s->read_buf[1] = 0U;

  (void)pin_init("VDD", INPUT);
  (void)pin_init("GND", INPUT);

  const i2c_config_t i2c_cfg = {
    .user_data = s,
    .address = MAX17048_ADDR,
    .scl = pin_init("SCL", INPUT_PULLUP),
    .sda = pin_init("SDA", INPUT_PULLUP),
    .connect = on_i2c_connect,
    .read = on_i2c_read,
    .write = on_i2c_write,
    .disconnect = on_i2c_disconnect,
  };
  (void)i2c_init(&i2c_cfg);
}
