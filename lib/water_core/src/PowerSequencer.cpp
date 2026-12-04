#include "water_core/PowerSequencer.h"

#include <cmath>

namespace water_core {

PowerSequencer::PowerSequencer(const NodeConfig& config,
                               IGpioController& gpio,
                               IUartPort& uart,
                               IClock& clock,
                               IPowerSleepController& sleepCtrl)
    : config_(config),
      gpio_(gpio),
      uart_(uart),
      clock_(clock),
      sleepCtrl_(sleepCtrl) {}

void PowerSequencer::releaseWakeHold() {
    const bool offLevel = config_.pins.sensorPowerActiveLow;
    gpio_.setGlobalDeepSleepHold(false);
    gpio_.setDeepSleepHold(config_.pins.sensorPowerEnPin, false);
    gpio_.configureOutput(config_.pins.sensorPowerEnPin, offLevel);
    sensorPowered_ = false;
}

void PowerSequencer::powerOnSensor() {
    const bool onLevel = !config_.pins.sensorPowerActiveLow;
    uart_.begin(config_.uart.baudRate, config_.pins.uartRxPin, config_.pins.uartTxPin);
    gpio_.write(config_.pins.sensorPowerEnPin, onLevel);
    sensorPowered_ = true;

    if (config_.uart.warmUpMs > 0U) {
        clock_.delayMs(config_.uart.warmUpMs);
    }
    if (config_.uart.flushAfterWarmUp) {
        uart_.flushInput();
    }
}

void PowerSequencer::isolateAndPowerOffSensor() {
    const bool offLevel = config_.pins.sensorPowerActiveLow;
    uart_.end();
    gpio_.configureInputHighZ(config_.pins.uartTxPin);
    gpio_.configureInputHighZ(config_.pins.uartRxPin);
    gpio_.write(config_.pins.sensorPowerEnPin, offLevel);
    sensorPowered_ = false;
}

std::uint64_t PowerSequencer::computeSleepDurationUs(float batterySocPct,
                                                     bool batteryValid,
                                                     bool sensorFault) const {
    const bool useLowBattery =
        batteryValid &&
        std::isfinite(batterySocPct) &&
        (batterySocPct < config_.lowBatterySleepThresholdPct);

    std::uint32_t seconds = config_.normalSleepSeconds;
    if (useLowBattery) {
        seconds = config_.lowBatterySleepSeconds;
    } else if (sensorFault) {
        seconds = config_.faultSleepSeconds;
    }

    if (seconds == 0U) {
        seconds = 1U;
    }
    return static_cast<std::uint64_t>(seconds) * 1000000ULL;
}

void PowerSequencer::enterDeepSleep(std::uint64_t durationUs) {
    const bool offLevel = config_.pins.sensorPowerActiveLow;
    if (sensorPowered_) {
        isolateAndPowerOffSensor();
    } else {
        gpio_.write(config_.pins.sensorPowerEnPin, offLevel);
    }

    gpio_.setDeepSleepHold(config_.pins.sensorPowerEnPin, true);
    gpio_.setGlobalDeepSleepHold(true);
    sleepCtrl_.enterDeepSleep(durationUs);
}

}  // namespace water_core
