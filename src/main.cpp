#include <Arduino.h>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.h.example"
#endif

#include "BlynkTransport.h"
#include "Esp32Hal.h"
#include "node_profiles.h"
#include "water_core/NodeRunner.h"

// Persist previous alert state in RTC slow memory across deep-sleep cycles for hysteresis
RTC_DATA_ATTR static bool s_rtcLowWaterAlert    = false;
RTC_DATA_ATTR static bool s_rtcTankFullAlert    = false;
RTC_DATA_ATTR static bool s_rtcLowBatteryAlert  = false;
RTC_DATA_ATTR static bool s_rtcSensorFaultAlert = false;

void setup() {
    const water_core::NodeConfig config = node_profiles::makeActiveNodeProfile();

    esp32_hal::Esp32GpioController gpio;
    esp32_hal::Esp32UartPort uart(Serial1);
    esp32_hal::Esp32I2cBus i2c(Wire);
    esp32_hal::Esp32Clock clock;
    esp32_hal::Esp32NetworkClient network(WIFI_SSID, WIFI_PASSWORD);
    esp32_hal::Esp32PowerSleepController powerSleep;
    blynk_transport::BlynkTransport transport(BLYNK_AUTH_TOKEN, "blr1.blynk.cloud");

    water_core::AlertFlags prevAlerts{};
    prevAlerts.lowWater    = s_rtcLowWaterAlert;
    prevAlerts.tankFull    = s_rtcTankFullAlert;
    prevAlerts.lowBattery  = s_rtcLowBatteryAlert;
    prevAlerts.sensorFault = s_rtcSensorFaultAlert;

    // Initialize I2C bus on canonical GPIO6 (SDA) / GPIO7 (SCL) for MAX17048 (0x36)
    (void)i2c.begin(config.pins.i2cSdaPin, config.pins.i2cSclPin, config.pins.i2cClockHz);

    water_core::NodeRunner runner(
        config,
        gpio,
        uart,
        i2c,
        clock,
        network,
        powerSleep,
        transport);

    const std::uint8_t resetReason = powerSleep.getResetReason();
    const water_core::CycleResult result = runner.runWakeCycle(resetReason, prevAlerts);

    // Save updated alert state before deep sleep (in case enterDeepSleep returns in stub/test environments)
    s_rtcLowWaterAlert    = result.alerts.lowWater;
    s_rtcTankFullAlert    = result.alerts.tankFull;
    s_rtcLowBatteryAlert  = result.alerts.lowBattery;
    s_rtcSensorFaultAlert = result.alerts.sensorFault;
}

void loop() {
    // Execution never reaches loop() on hardware because NodeRunner enters ESP32-C3 deep sleep.
}
