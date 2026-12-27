#include "wokwi-api.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SENSOR_MAX_INST 4U

typedef struct {
  pin_t pwr_en_n_pin;
  uart_dev_t uart;
  uint32_t depth_cm_attr;
  uint32_t fault_mode_attr;
} water_sensor_state_t;

static water_sensor_state_t g_instances[SENSOR_MAX_INST];
static uint32_t g_instance_count = 0U;

static void on_stream_timer(void *user_data) {
  water_sensor_state_t *s = (water_sensor_state_t *)user_data;

  /* Active-LOW power enable from GPIO5 -> R1 -> Q1 (AO3401A P-MOSFET):
   * Only stream frames when Q1 is ON (PWR_EN_N == LOW). */
  if (pin_read(s->pwr_en_n_pin) != LOW) {
    return;
  }

  uint32_t fault_mode = attr_read(s->fault_mode_attr);
  if (fault_mode == 2U) {
    /* Simulate disconnected / silent sensor (UART timeout) */
    return;
  }

  float depth_cm = attr_read_float(s->depth_cm_attr);
  if (depth_cm < 0.0f) {
    depth_cm = 0.0f;
  }
  if (depth_cm > 500.0f) {
    depth_cm = 500.0f;
  }

  uint16_t depth_mm = (uint16_t)(depth_cm * 10.0f + 0.5f);
  uint8_t hi = (uint8_t)((depth_mm >> 8) & 0xFFU);
  uint8_t lo = (uint8_t)(depth_mm & 0xFFU);
  uint8_t sum = (uint8_t)((0xFFU + hi + lo) & 0xFFU);

  if (fault_mode == 1U) {
    /* Simulate corrupted checksum */
    sum ^= 0xFFU;
  }

  uint8_t frame[4] = { 0xFFU, hi, lo, sum };
  (void)uart_write(s->uart, frame, 4U);
}

static void on_uart_rx(void *user_data, uint8_t byte) {
  (void)user_data;
  (void)byte;
}

void chip_init(void) {
  if (g_instance_count >= SENSOR_MAX_INST) {
    return;
  }
  water_sensor_state_t *s = &g_instances[g_instance_count++];

  s->depth_cm_attr = attr_init_float("waterDepthCm", 65.0f);
  s->fault_mode_attr = attr_init("faultMode", 0U);

  /* Pull-up mirrors R2 (100k to 3V3), keeping sensor OFF when GPIO5 is high-Z or HIGH */
  s->pwr_en_n_pin = pin_init("PWR_EN_N", INPUT_PULLUP);
  (void)pin_init("VCC", INPUT);
  (void)pin_init("GND", INPUT);

  const uart_config_t uart_cfg = {
    .user_data = s,
    .rx = pin_init("RX", INPUT),
    .tx = pin_init("TX", OUTPUT_HIGH),
    .baud_rate = 9600U,
    .rx_data = on_uart_rx,
    .write_done = NULL,
  };
  s->uart = uart_init(&uart_cfg);

  const timer_config_t timer_cfg = {
    .user_data = s,
    .callback = on_stream_timer,
  };
  timer_t t = timer_init(&timer_cfg);
  /* Stream a 4-byte UART frame every 60 ms while powered ON */
  timer_start(t, 60000U, true);
}
