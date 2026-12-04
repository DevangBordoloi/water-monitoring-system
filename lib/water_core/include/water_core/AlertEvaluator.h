#ifndef WATER_CORE_ALERT_EVALUATOR_H
#define WATER_CORE_ALERT_EVALUATOR_H

#include "water_core/Config.h"
#include "water_core/ITelemetryTransport.h"

namespace water_core {

class AlertEvaluator {
public:
    AlertEvaluator() = default;

    // Stateless evaluation (equivalent to previousAlerts = AlertFlags{}).
    static AlertFlags evaluate(const TelemetryReading& reading,
                               const AlertThresholds& thresholds);

    // Hysteresis-aware evaluation using previous alert state (e.g., persisted in RTC memory).
    static AlertFlags evaluate(const TelemetryReading& reading,
                               const AlertThresholds& thresholds,
                               const AlertFlags& previousAlerts);
};

}  // namespace water_core

#endif  // WATER_CORE_ALERT_EVALUATOR_H
