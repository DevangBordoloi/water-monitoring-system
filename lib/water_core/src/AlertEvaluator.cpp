#include "water_core/AlertEvaluator.h"

#include <cmath>

namespace water_core {

namespace {

float sanitizeHysteresis(float value) {
    if (!std::isfinite(value) || value < 0.0f) {
        return 0.0f;
    }
    return value;
}

}  // namespace

AlertFlags AlertEvaluator::evaluate(const TelemetryReading& reading,
                                    const AlertThresholds& thresholds) {
    return evaluate(reading, thresholds, AlertFlags{});
}

AlertFlags AlertEvaluator::evaluate(const TelemetryReading& reading,
                                    const AlertThresholds& thresholds,
                                    const AlertFlags& previousAlerts) {
    AlertFlags out{};

    const bool waterFinite = std::isfinite(reading.fillPercent);
    const bool waterValid = reading.waterReadingValid && waterFinite;

    const bool batteryFinite = std::isfinite(reading.batteryVolts) &&
                               std::isfinite(reading.batterySocPct);
    const bool batteryValid = reading.batteryReadingValid && batteryFinite;

    if (thresholds.enableSensorFaultAlert) {
        out.sensorFault = (!waterValid) || (!batteryValid) || (reading.sensorStatusMask != 0U);
    }

    const float hystPct = sanitizeHysteresis(thresholds.hysteresisPct);
    const float hystVolts = sanitizeHysteresis(thresholds.hysteresisVolts);

    if (waterValid) {
        if (thresholds.enableLowWaterAlert && std::isfinite(thresholds.lowWaterPct)) {
            const float limit = previousAlerts.lowWater
                ? (thresholds.lowWaterPct + hystPct)
                : thresholds.lowWaterPct;
            out.lowWater = (reading.fillPercent <= limit);
        }

        if (thresholds.enableTankFullAlert && std::isfinite(thresholds.tankFullPct)) {
            const float limit = previousAlerts.tankFull
                ? (thresholds.tankFullPct - hystPct)
                : thresholds.tankFullPct;
            out.tankFull = (reading.fillPercent >= limit);
        }
    }

    if (batteryValid) {
        bool socTriggered = false;
        if (thresholds.enableLowBatterySocAlert && std::isfinite(thresholds.lowBatteryPct)) {
            const float limit = previousAlerts.lowBattery
                ? (thresholds.lowBatteryPct + hystPct)
                : thresholds.lowBatteryPct;
            socTriggered = (reading.batterySocPct <= limit);
        }

        bool voltTriggered = false;
        if (thresholds.enableLowBatteryVoltAlert && std::isfinite(thresholds.lowBatteryVolts)) {
            const float limit = previousAlerts.lowBattery
                ? (thresholds.lowBatteryVolts + hystVolts)
                : thresholds.lowBatteryVolts;
            voltTriggered = (reading.batteryVolts <= limit);
        }

        out.lowBattery = socTriggered || voltTriggered;
    }

    return out;
}

}  // namespace water_core
