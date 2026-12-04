#ifndef WATER_CORE_POWER_SEQUENCER_H
#define WATER_CORE_POWER_SEQUENCER_H

#include <cstdint>
#include "water_core/Config.h"
#include "water_core/HalInterfaces.h"

namespace water_core {

class PowerSequencer {
public:
    PowerSequencer(const NodeConfig& config,
                   IGpioController& gpio,
                   IUartPort& uart,
                   IClock& clock,
                   IPowerSleepController& sleepCtrl);

    // Step 1: Release deep-sleep GPIO holds and drive sensorPowerEnPin to OFF level (U3 OFF).
    void releaseWakeHold();

    // Step 2: Configure UART, drive sensorPowerEnPin to ON level (U3 ON), wait warmUpMs.
    void powerOnSensor();

    // Step 4 (Pre-sleep safety): End UART, set TX/RX high-Z INPUT strictly
    // BEFORE driving sensorPowerEnPin to OFF level (U3 OFF). Idempotent.
    void isolateAndPowerOffSensor();

    // Computes normal, fault, or low-battery adaptive sleep interval in microseconds.
    std::uint64_t computeSleepDurationUs(float batterySocPct,
                                         bool batteryValid,
                                         bool sensorFault = false) const;

    // Step 5: Guarantees sensor isolation, enables GPIO5 deep-sleep hold + global hold,
    // and enters deep sleep.
    void enterDeepSleep(std::uint64_t durationUs);

    bool isSensorPowered() const { return sensorPowered_; }

private:
    const NodeConfig& config_;
    IGpioController& gpio_;
    IUartPort& uart_;
    IClock& clock_;
    IPowerSleepController& sleepCtrl_;
    bool sensorPowered_ = false;
};

}  // namespace water_core

#endif  // WATER_CORE_POWER_SEQUENCER_H
