#include "MockHal.h"
#include "TestHarness.h"
#include "water_core/AlertEvaluator.h"
#include "water_core/PowerSequencer.h"

#include <limits>

TEST_CASE(AlertsAndPower, AlertThresholds_AndHysteresis) {
    water_core::AlertThresholds thr{};
    thr.lowWaterPct = 20.0f;
    thr.tankFullPct = 95.0f;
    thr.lowBatteryPct = 20.0f;
    thr.lowBatteryVolts = 3.45f;
    thr.hysteresisPct = 2.0f;
    thr.hysteresisVolts = 0.05f;

    water_core::TelemetryReading rd{};
    rd.waterReadingValid = true;
    rd.batteryReadingValid = true;
    rd.fillPercent = 50.0f;
    rd.batterySocPct = 60.0f;
    rd.batteryVolts = 3.85f;

    // Nominal: no alerts
    auto fNominal = water_core::AlertEvaluator::evaluate(rd, thr);
    EXPECT_FALSE(fNominal.anyActive());

    // Trigger lowWater at exact boundary 20.0%
    rd.fillPercent = 20.0f;
    auto fLow = water_core::AlertEvaluator::evaluate(rd, thr);
    EXPECT_TRUE(fLow.lowWater);
    EXPECT_FALSE(fLow.tankFull);

    // Hysteresis keeps lowWater active at 21.5% (<= 20 + 2), clears at 22.1%
    rd.fillPercent = 21.5f;
    auto fSticky = water_core::AlertEvaluator::evaluate(rd, thr, fLow);
    EXPECT_TRUE(fSticky.lowWater);
    rd.fillPercent = 22.1f;
    auto fCleared = water_core::AlertEvaluator::evaluate(rd, thr, fSticky);
    EXPECT_FALSE(fCleared.lowWater);

    // Tank full at 95.0%, sticky at 93.5%, clears at 92.9%
    rd.fillPercent = 95.0f;
    auto fFull = water_core::AlertEvaluator::evaluate(rd, thr);
    EXPECT_TRUE(fFull.tankFull);
    rd.fillPercent = 93.5f;
    EXPECT_TRUE(water_core::AlertEvaluator::evaluate(rd, thr, fFull).tankFull);
    rd.fillPercent = 92.9f;
    EXPECT_FALSE(water_core::AlertEvaluator::evaluate(rd, thr, fFull).tankFull);

    // Low battery by voltage alone even when SOC is 40%
    rd.fillPercent = 50.0f;
    rd.batterySocPct = 40.0f;
    rd.batteryVolts = 3.45f;
    auto fLowBattV = water_core::AlertEvaluator::evaluate(rd, thr);
    EXPECT_TRUE(fLowBattV.lowBattery);
    rd.batteryVolts = 3.48f;  // Sticky <= 3.45 + 0.05
    EXPECT_TRUE(water_core::AlertEvaluator::evaluate(rd, thr, fLowBattV).lowBattery);
    rd.batteryVolts = 3.51f;
    EXPECT_FALSE(water_core::AlertEvaluator::evaluate(rd, thr, fLowBattV).lowBattery);
}

TEST_CASE(AlertsAndPower, Alert_FaultGatedAndNanSafe) {
    water_core::AlertThresholds thr{};
    const float qnan = std::numeric_limits<float>::quiet_NaN();

    // Faulted water reading with 0.0% fill must NOT raise lowWater, only sensorFault
    water_core::TelemetryReading badWater{};
    badWater.waterReadingValid = false;
    badWater.fillPercent = 0.0f;
    badWater.batteryReadingValid = true;
    badWater.batterySocPct = 80.0f;
    badWater.batteryVolts = 4.0f;
    auto fBadWater = water_core::AlertEvaluator::evaluate(badWater, thr);
    EXPECT_TRUE(fBadWater.sensorFault);
    EXPECT_FALSE(fBadWater.lowWater);
    EXPECT_FALSE(fBadWater.tankFull);
    EXPECT_FALSE(fBadWater.lowBattery);

    // Faulted battery reading with 0% / 0V must NOT raise lowBattery, only sensorFault
    water_core::TelemetryReading badBatt{};
    badBatt.waterReadingValid = true;
    badBatt.fillPercent = 50.0f;
    badBatt.batteryReadingValid = false;
    badBatt.batterySocPct = 0.0f;
    badBatt.batteryVolts = 0.0f;
    auto fBadBatt = water_core::AlertEvaluator::evaluate(badBatt, thr);
    EXPECT_TRUE(fBadBatt.sensorFault);
    EXPECT_FALSE(fBadBatt.lowBattery);
    EXPECT_FALSE(fBadBatt.lowWater);

    // NaN values safely treated as sensorFault with no false threshold alerts
    water_core::TelemetryReading nanRd{};
    nanRd.waterReadingValid = true;
    nanRd.fillPercent = qnan;
    nanRd.batteryReadingValid = true;
    nanRd.batterySocPct = qnan;
    nanRd.batteryVolts = qnan;
    auto fNan = water_core::AlertEvaluator::evaluate(nanRd, thr);
    EXPECT_TRUE(fNan.sensorFault);
    EXPECT_FALSE(fNan.lowWater);
    EXPECT_FALSE(fNan.tankFull);
    EXPECT_FALSE(fNan.lowBattery);
}

TEST_CASE(AlertsAndPower, PowerSeq_StrictIsolationAndSleepOrder) {
    water_core_test::MockHalBundle hal;
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();
    cfg.uart.warmUpMs = 400U;

    water_core::PowerSequencer seq(cfg, hal.gpio, hal.uart, hal.clock, hal.sleep);

    seq.releaseWakeHold();
    seq.powerOnSensor();
    EXPECT_TRUE(seq.isSensorPowered());
    seq.isolateAndPowerOffSensor();
    EXPECT_FALSE(seq.isSensorPowered());

    const std::uint64_t sleepUs = seq.computeSleepDurationUs(75.0f, true, false);
    seq.enterDeepSleep(sleepUs);

    const auto& rec = hal.recorder;
    const auto idxGlobalRel = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.setGlobalDeepSleepHold", -1, 0);
    const auto idxPinRel = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.setDeepSleepHold", 5, 0);
    const auto idxCfgOut = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.configureOutput", 5, 1);
    const auto idxUartBeg = rec.findFirst(water_core_test::HalCategory::Uart, "uart.begin");
    const auto idxPwrOn = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.write", 5, 0);
    const auto idxDelay = rec.findFirstWithValue(water_core_test::HalCategory::Clock, "clock.delayMs", -1, 400);
    const auto idxUartEnd = rec.findFirst(water_core_test::HalCategory::Uart, "uart.end");
    const auto idxTxHiZ = rec.findFirst(water_core_test::HalCategory::Gpio, "gpio.configureInputHighZ", 0);
    const auto idxRxHiZ = rec.findFirst(water_core_test::HalCategory::Gpio, "gpio.configureInputHighZ", 1);
    const auto idxPwrOff = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.write", 5, 1);
    const auto idxPinHold = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.setDeepSleepHold", 5, 1);
    const auto idxGlobalHold = rec.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.setGlobalDeepSleepHold", -1, 1);
    const auto idxSleep = rec.findFirst(water_core_test::HalCategory::Sleep, "sleep.enterDeepSleep");

    EXPECT_TRUE(rec.occursBefore(idxGlobalRel, idxPwrOn));
    EXPECT_TRUE(rec.occursBefore(idxPinRel, idxPwrOn));
    EXPECT_TRUE(rec.occursBefore(idxCfgOut, idxPwrOn));
    EXPECT_TRUE(rec.occursBefore(idxUartBeg, idxPwrOn));
    EXPECT_TRUE(rec.occursBefore(idxPwrOn, idxDelay));
    EXPECT_TRUE(rec.occursBefore(idxDelay, idxUartEnd));
    EXPECT_TRUE(rec.occursBefore(idxUartEnd, idxPwrOff));
    EXPECT_TRUE(rec.occursBefore(idxTxHiZ, idxPwrOff));
    EXPECT_TRUE(rec.occursBefore(idxRxHiZ, idxPwrOff));
    EXPECT_TRUE(rec.occursBefore(idxPwrOff, idxPinHold));
    EXPECT_TRUE(rec.occursBefore(idxPinHold, idxGlobalHold));
    EXPECT_TRUE(rec.occursBefore(idxGlobalHold, idxSleep));

    EXPECT_EQ(hal.gpio.pins[0].mode, water_core_test::MockGpioController::PinMode::InputHighZ);
    EXPECT_EQ(hal.gpio.pins[1].mode, water_core_test::MockGpioController::PinMode::InputHighZ);
    EXPECT_TRUE(hal.gpio.pins[5].high);
    EXPECT_TRUE(hal.gpio.pins[5].deepSleepHold);
    EXPECT_TRUE(hal.gpio.globalDeepSleepHold);
    EXPECT_TRUE(hal.sleep.sleepCalled);
    EXPECT_EQ(hal.sleep.lastDurationUs, 600000000ULL);
}

TEST_CASE(AlertsAndPower, PowerSeq_AdaptiveSleepAnd64BitDuration) {
    water_core_test::MockHalBundle hal;
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();

    water_core::PowerSequencer seq(cfg, hal.gpio, hal.uart, hal.clock, hal.sleep);

    EXPECT_EQ(seq.computeSleepDurationUs(24.9f, true, false), 1800000000ULL);
    EXPECT_EQ(seq.computeSleepDurationUs(25.0f, true, false), 600000000ULL);
    EXPECT_EQ(seq.computeSleepDurationUs(0.0f, false, true), 600000000ULL);

    // Zero sleep seconds clamped to 1 second; large sleep avoids 32-bit overflow
    cfg.normalSleepSeconds = 0U;
    EXPECT_EQ(seq.computeSleepDurationUs(80.0f, true, false), 1000000ULL);

    cfg.normalSleepSeconds = 7200U;  // 7.2e9 us > UINT32_MAX
    EXPECT_EQ(seq.computeSleepDurationUs(80.0f, true, false), 7200000000ULL);
}
