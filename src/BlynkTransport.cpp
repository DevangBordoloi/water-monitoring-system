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
                               std::uint16_t serverPort,
                               const water_core::AlertFlags* previousAlerts,
                               water_core::AlertFlags* persistAlertsTarget)
    : authToken_(authToken),
      serverHost_(serverHost),
      serverPort_(serverPort),
      previousAlerts_(previousAlerts),
      persistAlertsTarget_(persistAlertsTarget) {}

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

    // Fire Blynk IoT alert events only on rising-edge transitions (false -> true)
    // so steady-state alerts do not exhaust Blynk's daily per-device event quota.
    const bool prevLowWater    = (previousAlerts_ != nullptr) && previousAlerts_->lowWater;
    const bool prevTankFull    = (previousAlerts_ != nullptr) && previousAlerts_->tankFull;
    const bool prevLowBattery  = (previousAlerts_ != nullptr) && previousAlerts_->lowBattery;
    const bool prevSensorFault = (previousAlerts_ != nullptr) && previousAlerts_->sensorFault;

    if (alerts.lowWater && !prevLowWater) {
        Blynk.logEvent(kEventLowWater, "Water level below low threshold");
    }
    if (alerts.tankFull && !prevTankFull) {
        Blynk.logEvent(kEventTankFull, "Tank level reached full threshold");
    }
    if (alerts.lowBattery && !prevLowBattery) {
        Blynk.logEvent(kEventLowBattery, "Solar node battery low");
    }
    if (alerts.sensorFault && !prevSensorFault) {
        Blynk.logEvent(kEventSensorFault, "Water level UART sensor fault");
    }

    // Persist active alert state to RTC memory BEFORE enterDeepSleep() resets the CPU.
    if (persistAlertsTarget_ != nullptr) {
        *persistAlertsTarget_ = alerts;
    }

    // Pump Blynk.run() briefly so all queued virtualWrite & logEvent TCP frames
    // are flushed and acknowledged by blynk.cloud before disconnect() + deep sleep.
    for (int i = 0; i < 20; ++i) {
        Blynk.run();
        ::delay(20);
    }
    return true;
}

void BlynkTransport::disconnect() {
    if (connected_ || Blynk.connected()) {
        Blynk.disconnect();
    }
    connected_ = false;
}

}  // namespace blynk_transport
