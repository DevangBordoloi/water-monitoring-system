// Roof node firmware for Option C (no direct Wi-Fi on the roof).
// Build with: pio run -e roof_bridge
//
// Same wake cycle as src/main.cpp, but telemetry goes to the 1st-floor bridge over
// ESP-NOW Long-Range instead of joining the home router and talking to Blynk.
// NodeRunner requires network_.connect() to succeed before it opens the transport,
// so a pass-through network client stands in for the router association.

#include <Arduino.h>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.h.example"
#endif

#include "Esp32Hal.h"
#include "OptionCSenderTransport.h"
#include "node_profiles.h"
#include "water_core/NodeRunner.h"

#if !defined(BRIDGE_MAC_BYTES) || !defined(BRIDGE_WIFI_CHANNEL)
#error "Define BRIDGE_MAC_BYTES and BRIDGE_WIFI_CHANNEL in src/secrets.h (see secrets.h.example)."
#endif

namespace {

// No router association: the radio is configured by OptionCSenderTransport::connect().
class BridgeNetworkClient final : public water_core::INetworkClient {
public:
    BridgeNetworkClient() = default;
    bool connect(std::uint32_t /*timeoutMs*/, std::int32_t& outRssiDbm) override {
        outRssiDbm = 0;  // No router link on this path; V5 stays 0 for this node.
        return true;
    }
    void disconnect() override {}
    bool isConnected() const override { return true; }
};

}  // namespace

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
    BridgeNetworkClient network;
    esp32_hal::Esp32PowerSleepController powerSleep;

    static const std::uint8_t kBridgeMac[6] = BRIDGE_MAC_BYTES;
    option_c_bridge::OptionCSenderTransport transport(kBridgeMac, BRIDGE_WIFI_CHANNEL);

    water_core::AlertFlags prevAlerts{};
    prevAlerts.lowWater    = s_rtcLowWaterAlert;
    prevAlerts.tankFull    = s_rtcTankFullAlert;
    prevAlerts.lowBattery  = s_rtcLowBatteryAlert;
    prevAlerts.sensorFault = s_rtcSensorFaultAlert;

    (void)i2c.begin(config.pins.i2cSdaPin, config.pins.i2cSclPin, config.pins.i2cClockHz);

    water_core::NodeRunner runner(config, gpio, uart, i2c, clock, network, powerSleep, transport);

    const std::uint8_t resetReason = powerSleep.getResetReason();
    const water_core::CycleResult result = runner.runWakeCycle(resetReason, prevAlerts);

    s_rtcLowWaterAlert    = result.alerts.lowWater;
    s_rtcTankFullAlert    = result.alerts.tankFull;
    s_rtcLowBatteryAlert  = result.alerts.lowBattery;
    s_rtcSensorFaultAlert = result.alerts.sensorFault;
}

void loop() {}
