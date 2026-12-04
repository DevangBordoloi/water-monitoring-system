#include "water_core/NodeRunner.h"

#include "water_core/AlertEvaluator.h"
#include "water_core/PowerSequencer.h"

namespace water_core {

namespace {

bool timeElapsedExceeded(std::uint32_t elapsedMs, std::uint32_t limitMs) {
    return elapsedMs > limitMs;
}

}  // namespace

NodeRunner::NodeRunner(const NodeConfig& config,
                       IGpioController& gpio,
                       IUartPort& uart,
                       II2cBus& i2c,
                       IClock& clock,
                       INetworkClient& network,
                       IPowerSleepController& powerSleep,
                       ITelemetryTransport& transport)
    : config_(config),
      gpio_(gpio),
      uart_(uart),
      i2c_(i2c),
      clock_(clock),
      network_(network),
      powerSleep_(powerSleep),
      transport_(transport) {}

CycleResult NodeRunner::runWakeCycle(std::uint8_t resetReason,
                                     const AlertFlags& previousAlerts) {
    const std::uint32_t cycleStartMs = clock_.millis();

    CycleResult result{};
    result.resetReason = resetReason;

    PowerSequencer sequencer(config_, gpio_, uart_, clock_, powerSleep_);

    // Phase 1: Wake hold release & U3 power-on
    sequencer.releaseWakeHold();
    sequencer.powerOnSensor();

    // Phase 2: U3 UART water sensor acquisition
    UartWaterSensor waterSensor(config_.uart, uart_, clock_);
    result.sensor = waterSensor.readReading();

    // Phase 3: MAX17048 fuel gauge acquisition
    if (i2c_.begin(config_.pins.i2cSdaPin, config_.pins.i2cSclPin, config_.pins.i2cClockHz)) {
        Max17048Driver fuelGauge(i2c_, Max17048Driver::kI2cAddress);
        const Max17048Reading fgReading = fuelGauge.read();
        result.batteryStatus = fgReading.status;
        result.batteryValid = fgReading.valid;
        result.batteryVolts = fgReading.volts;
        result.batterySocPct = fgReading.socPercent;
    } else {
        result.batteryStatus = Max17048Status::I2cBusError;
        result.batteryValid = false;
    }

    // Phase 4: Isolate UART GPIOs & power off U3 strictly BEFORE Wi-Fi/telemetry
    sequencer.isolateAndPowerOffSensor();

    // Phase 5: Tank calibration & alert evaluation
    if (result.sensor.valid) {
        result.calibration = TankCalibration::calculate(config_.tank, result.sensor.distanceCm);
    } else {
        result.calibration = CalibrationResult{};
    }

    const bool waterValid = result.sensor.valid && result.calibration.valid;
    std::uint16_t statusMask = result.sensor.statusMask;
    if (!result.batteryValid) {
        statusMask |= SENSOR_FAULT_FUEL_GAUGE_I2C;
    }
    if (result.sensor.valid && !result.calibration.valid) {
        statusMask |= SENSOR_FAULT_CALIBRATION_CONFIG;
    }

    TelemetryReading telemetry{};
    telemetry.nodeId = config_.nodeId;
    telemetry.depthCm = waterValid ? result.calibration.depthCm : 0.0f;
    telemetry.fillPercent = waterValid ? result.calibration.fillPercent : 0.0f;
    telemetry.volumeLiters = waterValid ? result.calibration.volumeLiters : 0.0f;
    telemetry.waterReadingValid = waterValid;
    telemetry.batteryVolts = result.batteryValid ? result.batteryVolts : 0.0f;
    telemetry.batterySocPct = result.batteryValid ? result.batterySocPct : 0.0f;
    telemetry.batteryReadingValid = result.batteryValid;
    telemetry.rssiDbm = 0;
    telemetry.sensorStatusMask = statusMask;
    telemetry.resetReason = resetReason;

    result.alerts = AlertEvaluator::evaluate(telemetry, config_.alerts, previousAlerts);

    // Phase 6: Bounded Wi-Fi connect fail-safe & telemetry publish
    if (config_.wifiConnectTimeoutMs == 0U) {
        result.wifiConnected = false;
        result.wifiTimedOut = true;
        network_.disconnect();
    } else {
        const std::uint32_t wifiStartMs = clock_.millis();
        std::int32_t rssiDbm = 0;
        const bool netOk = network_.connect(config_.wifiConnectTimeoutMs, rssiDbm);
        const std::uint32_t wifiElapsedMs = clock_.millis() - wifiStartMs;
        const bool timedOut = timeElapsedExceeded(wifiElapsedMs, config_.wifiConnectTimeoutMs);

        result.rssiDbm = rssiDbm;
        result.wifiTimedOut = timedOut;
        telemetry.rssiDbm = rssiDbm;

        if (!netOk || timedOut) {
            result.wifiConnected = false;
            network_.disconnect();
        } else {
            result.wifiConnected = true;
            telemetry.wakeDurationMs = clock_.millis() - cycleStartMs;

            const bool txConnected = (config_.publishTimeoutMs > 0U)
                ? transport_.connect(config_.publishTimeoutMs)
                : false;
            result.transportConnected = txConnected;

            if (txConnected) {
                result.telemetryPublished = transport_.publish(telemetry, result.alerts);
                transport_.disconnect();
            }
            network_.disconnect();
        }
    }

    // Phase 7: Adaptive deep sleep
    result.sleepDurationUs = sequencer.computeSleepDurationUs(
        result.batterySocPct,
        result.batteryValid,
        result.alerts.sensorFault);
    sequencer.enterDeepSleep(result.sleepDurationUs);

    return result;
}

}  // namespace water_core
