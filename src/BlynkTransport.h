#ifndef WATER_MONITOR_BLYNK_TRANSPORT_H
#define WATER_MONITOR_BLYNK_TRANSPORT_H

#include <cstdint>
#include "water_core/ITelemetryTransport.h"

namespace blynk_transport {

// Blynk IoT Virtual Pin Datastream Map
static constexpr int kVpinDepthCm          = 0;  // V0: Water Depth (cm)
static constexpr int kVpinFillPercent      = 1;  // V1: Tank Fill (%)
static constexpr int kVpinVolumeLiters     = 2;  // V2: Water Volume (Liters)
static constexpr int kVpinBatteryVolts     = 3;  // V3: Battery Voltage (V)
static constexpr int kVpinBatterySocPct    = 4;  // V4: Battery State of Charge (%)
static constexpr int kVpinRssiDbm          = 5;  // V5: Wi-Fi RSSI (dBm)
static constexpr int kVpinSensorStatusMask = 6;  // V6: Sensor Diagnostic Bitmask
static constexpr int kVpinNodeId           = 7;  // V7: Node ID (0 = Roof, 1 = Courtyard)

// Blynk IoT Event Codes
static constexpr const char* kEventLowWater    = "low_water";
static constexpr const char* kEventTankFull    = "tank_full";
static constexpr const char* kEventLowBattery  = "low_battery";
static constexpr const char* kEventSensorFault = "sensor_fault";

class BlynkTransport final : public water_core::ITelemetryTransport {
public:
    explicit BlynkTransport(const char* authToken,
                            const char* serverHost = "blynk.cloud",
                            std::uint16_t serverPort = 80U,
                            const water_core::AlertFlags* previousAlerts = nullptr,
                            water_core::AlertFlags* persistAlertsTarget = nullptr);
    ~BlynkTransport() override = default;

    // Non-blocking connection using Blynk.config() + Blynk.connect(timeoutMs).
    // Never uses blocking Blynk.begin() so solar nodes cannot hang if cloud is unreachable.
    bool connect(std::uint32_t timeoutMs) override;

    // Publishes virtual pins V0..V7 and triggers Blynk.logEvent() on rising-edge alerts.
    bool publish(const water_core::TelemetryReading& reading,
                 const water_core::AlertFlags& alerts) override;

    void disconnect() override;

private:
    const char* authToken_;
    const char* serverHost_;
    std::uint16_t serverPort_;
    const water_core::AlertFlags* previousAlerts_ = nullptr;
    water_core::AlertFlags* persistAlertsTarget_ = nullptr;
    bool connected_ = false;
};

}  // namespace blynk_transport

#endif  // WATER_MONITOR_BLYNK_TRANSPORT_H
