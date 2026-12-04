#include "BlynkTransport.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.h.example"
#endif

#include <Arduino.h>
#include <WiFi.h>
#include <BlynkSimpleEsp32.h>

namespace blynk_transport {

BlynkTransport::BlynkTransport(const char* authToken,
                               const char* serverHost,
                               std::uint16_t serverPort)
    : authToken_(authToken),
      serverHost_(serverHost),
      serverPort_(serverPort) {}

bool BlynkTransport::connect(std::uint32_t timeoutMs) {
    if (authToken_ == nullptr || authToken_[0] == '\0' || timeoutMs == 0U) {
        connected_ = false;
        return false;
    }

    // Configure non-blocking Blynk client on top of the already-connected WiFi station
    Blynk.config(authToken_, serverHost_, serverPort_);
    connected_ = Blynk.connect(timeoutMs);
    return connected_;
}

bool BlynkTransport::publish(const water_core::TelemetryReading& reading,
                             const water_core::AlertFlags& alerts) {
    if (!connected_ || !Blynk.connected()) {
        return false;
    }

    // Push telemetry metrics to Blynk Virtual Pins V0..V7
    Blynk.virtualWrite(kVpinDepthCm, reading.depthCm);
    Blynk.virtualWrite(kVpinFillPercent, reading.fillPercent);
    Blynk.virtualWrite(kVpinVolumeLiters, reading.volumeLiters);
    Blynk.virtualWrite(kVpinBatteryVolts, reading.batteryVolts);
    Blynk.virtualWrite(kVpinBatterySocPct, reading.batterySocPct);
    Blynk.virtualWrite(kVpinRssiDbm, reading.rssiDbm);
    Blynk.virtualWrite(kVpinSensorStatusMask, static_cast<int>(reading.sensorStatusMask));
    Blynk.virtualWrite(kVpinNodeId, static_cast<int>(reading.nodeId));

    // Fire Blynk IoT alert events for any active threshold conditions
    if (alerts.lowWater) {
        Blynk.logEvent(kEventLowWater, "Water level below low threshold");
    }
    if (alerts.tankFull) {
        Blynk.logEvent(kEventTankFull, "Tank level reached full threshold");
    }
    if (alerts.lowBattery) {
        Blynk.logEvent(kEventLowBattery, "Solar node battery low");
    }
    if (alerts.sensorFault) {
        Blynk.logEvent(kEventSensorFault, "Water level UART sensor fault");
    }

    Blynk.run();
    return true;
}

void BlynkTransport::disconnect() {
    if (connected_ || Blynk.connected()) {
        Blynk.disconnect();
    }
    connected_ = false;
}

}  // namespace blynk_transport
