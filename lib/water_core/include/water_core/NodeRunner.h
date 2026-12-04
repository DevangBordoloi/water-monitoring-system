#ifndef WATER_CORE_NODE_RUNNER_H
#define WATER_CORE_NODE_RUNNER_H

#include <cstdint>
#include "water_core/Config.h"
#include "water_core/HalInterfaces.h"
#include "water_core/ITelemetryTransport.h"
#include "water_core/Max17048Driver.h"
#include "water_core/TankCalibration.h"
#include "water_core/UartWaterSensor.h"

namespace water_core {

struct CycleResult {
    SensorReading sensor{};
    CalibrationResult calibration{};
    float batteryVolts = 0.0f;
    float batterySocPct = 0.0f;
    bool batteryValid = false;
    Max17048Status batteryStatus = Max17048Status::Ok;
    AlertFlags alerts{};
    std::int32_t rssiDbm = 0;
    bool wifiConnected = false;
    bool wifiTimedOut = false;
    bool transportConnected = false;
    bool telemetryPublished = false;
    std::uint64_t sleepDurationUs = 0U;
    std::uint8_t resetReason = 0U;
};

class NodeRunner {
public:
    NodeRunner(const NodeConfig& config,
               IGpioController& gpio,
               IUartPort& uart,
               II2cBus& i2c,
               IClock& clock,
               INetworkClient& network,
               IPowerSleepController& powerSleep,
               ITelemetryTransport& transport);

    // Executes one full deterministic wake-to-sleep monitoring cycle.
    // Guarantees pre-sleep U3 isolation and bounded network timeout fail-safe.
    CycleResult runWakeCycle(std::uint8_t resetReason = 0U,
                             const AlertFlags& previousAlerts = AlertFlags{});

private:
    const NodeConfig& config_;
    IGpioController& gpio_;
    IUartPort& uart_;
    II2cBus& i2c_;
    IClock& clock_;
    INetworkClient& network_;
    IPowerSleepController& powerSleep_;
    ITelemetryTransport& transport_;
};

}  // namespace water_core

#endif  // WATER_CORE_NODE_RUNNER_H
