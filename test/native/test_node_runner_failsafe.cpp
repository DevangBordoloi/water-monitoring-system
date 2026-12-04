#include "MockHal.h"
#include "MockTransport.h"
#include "TestHarness.h"
#include "water_core/NodeRunner.h"

#include <vector>

namespace {

std::vector<std::uint8_t> makeSensorFrame(std::uint16_t rawMm) {
    const std::uint8_t h = static_cast<std::uint8_t>((rawMm >> 8U) & 0xFFU);
    const std::uint8_t l = static_cast<std::uint8_t>(rawMm & 0xFFU);
    const std::uint8_t sum = static_cast<std::uint8_t>(0xFFU + h + l);
    return {0xFFU, h, l, sum};
}

void seedHealthyFuelGauge(water_core_test::MockI2cBus& i2c,
                          std::uint16_t vcellRaw = 0xC800U,  // 4.000 V
                          std::uint16_t socRaw = 0x5000U) {  // 80.0 %
    i2c.setReg16BE(0x36U, 0x08U, 0x0012U);
    i2c.setReg16BE(0x36U, 0x02U, vcellRaw);
    i2c.setReg16BE(0x36U, 0x04U, socRaw);
}

}  // namespace

TEST_CASE(NodeRunnerFailsafe, NominalWakeCycle_RoofAndCourtyard) {
    // Roof node: Vertical Cylinder (D=110cm, maxDepth=120cm), depth = 60 cm (50%)
    {
        water_core_test::MockHalBundle hal;
        water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
        water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();

        for (int i = 0; i < 5; ++i) {
            hal.uart.pushRxBytes(makeSensorFrame(600U));  // 60.0 cm
        }
        seedHealthyFuelGauge(hal.i2c);

        water_core::NodeRunner runner(
            cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
        const auto res = runner.runWakeCycle(5U);

        EXPECT_TRUE(res.sensor.valid);
        EXPECT_TRUE(res.calibration.valid);
        EXPECT_TRUE(res.batteryValid);
        EXPECT_TRUE(res.wifiConnected);
        EXPECT_FALSE(res.wifiTimedOut);
        EXPECT_TRUE(res.transportConnected);
        EXPECT_TRUE(res.telemetryPublished);
        EXPECT_FALSE(res.alerts.anyActive());

        EXPECT_EQ(transport.connectCount, static_cast<std::size_t>(1U));
        EXPECT_EQ(transport.publishCount, static_cast<std::size_t>(1U));
        EXPECT_EQ(transport.disconnectCount, static_cast<std::size_t>(1U));
        EXPECT_EQ(hal.network.disconnectCount, static_cast<std::size_t>(1U));
        EXPECT_TRUE(hal.sleep.sleepCalled);
        EXPECT_EQ(transport.lastReading.nodeId, water_core::NodeId::Roof);
        EXPECT_NEAR(transport.lastReading.fillPercent, 50.0f, 0.05f);
        EXPECT_NEAR(transport.lastReading.batteryVolts, 4.0f, 0.01f);
        EXPECT_NEAR(transport.lastReading.batterySocPct, 80.0f, 0.05f);
        EXPECT_EQ(transport.lastReading.rssiDbm, -64);

        // Critical invariant: U3 isolated & powered off strictly BEFORE Wi-Fi connect
        const auto idxUartEnd = hal.recorder.findFirst(water_core_test::HalCategory::Uart, "uart.end");
        const auto idxTxHiZ = hal.recorder.findFirst(water_core_test::HalCategory::Gpio, "gpio.configureInputHighZ", 0);
        const auto idxRxHiZ = hal.recorder.findFirst(water_core_test::HalCategory::Gpio, "gpio.configureInputHighZ", 1);
        const auto idxU3Off = hal.recorder.findFirstWithValue(water_core_test::HalCategory::Gpio, "gpio.write", 5, 1);
        const auto idxNetConn = hal.recorder.findFirst(water_core_test::HalCategory::Network, "net.connect");
        const auto idxTxPub = hal.recorder.findFirst(water_core_test::HalCategory::Transport, "tx.publish");
        const auto idxSleep = hal.recorder.findFirst(water_core_test::HalCategory::Sleep, "sleep.enterDeepSleep");

        EXPECT_TRUE(hal.recorder.occursBefore(idxUartEnd, idxU3Off));
        EXPECT_TRUE(hal.recorder.occursBefore(idxTxHiZ, idxU3Off));
        EXPECT_TRUE(hal.recorder.occursBefore(idxRxHiZ, idxU3Off));
        EXPECT_TRUE(hal.recorder.occursBefore(idxU3Off, idxNetConn));
        EXPECT_TRUE(hal.recorder.occursBefore(idxNetConn, idxTxPub));
        EXPECT_TRUE(hal.recorder.occursBefore(idxTxPub, idxSleep));
    }

    // Courtyard node: Rectangular (100x150x100cm = 1500L), depth = 15cm (15% -> lowWater)
    {
        water_core_test::MockHalBundle hal;
        water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
        water_core::NodeConfig cfg = water_core::makeDefaultCourtyardConfig();

        for (int i = 0; i < 5; ++i) {
            hal.uart.pushRxBytes(makeSensorFrame(150U));  // 15.0 cm
        }
        seedHealthyFuelGauge(hal.i2c);

        water_core::NodeRunner runner(
            cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
        const auto res = runner.runWakeCycle();

        EXPECT_TRUE(res.telemetryPublished);
        EXPECT_TRUE(res.alerts.lowWater);
        EXPECT_EQ(transport.lastReading.nodeId, water_core::NodeId::Courtyard);
        EXPECT_NEAR(transport.lastReading.volumeLiters, 225.0f, 0.1f);
        EXPECT_NEAR(transport.lastReading.fillPercent, 15.0f, 0.05f);
    }
}

TEST_CASE(NodeRunnerFailsafe, WifiConnectFailed_SkipsPublishAndSleeps) {
    water_core_test::MockHalBundle hal;
    water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();
    cfg.wifiConnectTimeoutMs = 10000U;

    for (int i = 0; i < 5; ++i) {
        hal.uart.pushRxBytes(makeSensorFrame(600U));
    }
    seedHealthyFuelGauge(hal.i2c);

    hal.network.shouldConnect = false;
    hal.network.connectLatencyMs = 10000U;

    water_core::NodeRunner runner(
        cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
    const auto res = runner.runWakeCycle();

    EXPECT_FALSE(res.wifiConnected);
    EXPECT_FALSE(res.wifiTimedOut);
    EXPECT_FALSE(res.transportConnected);
    EXPECT_FALSE(res.telemetryPublished);
    EXPECT_EQ(hal.network.connectCount, static_cast<std::size_t>(1U));
    EXPECT_EQ(hal.network.lastConnectTimeoutMs, 10000U);
    EXPECT_EQ(transport.connectCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(transport.publishCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(hal.network.disconnectCount, static_cast<std::size_t>(1U));
    EXPECT_TRUE(hal.sleep.sleepCalled);
    EXPECT_TRUE(hal.gpio.pins[5].high);  // U3 powered off
    EXPECT_EQ(hal.gpio.pins[0].mode, water_core_test::MockGpioController::PinMode::InputHighZ);
    EXPECT_EQ(hal.gpio.pins[1].mode, water_core_test::MockGpioController::PinMode::InputHighZ);
}

TEST_CASE(NodeRunnerFailsafe, WifiTimeoutOverrun_CaughtByClockCheck) {
    water_core_test::MockHalBundle hal;
    water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();
    cfg.wifiConnectTimeoutMs = 10000U;

    for (int i = 0; i < 5; ++i) {
        hal.uart.pushRxBytes(makeSensorFrame(600U));
    }
    seedHealthyFuelGauge(hal.i2c);

    // Even if underlying client returns true, exceeding timeoutMs triggers fail-safe
    hal.network.shouldConnect = true;
    hal.network.connectLatencyMs = 10500U;

    water_core::NodeRunner runner(
        cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
    const auto res = runner.runWakeCycle();

    EXPECT_TRUE(res.wifiTimedOut);
    EXPECT_FALSE(res.wifiConnected);
    EXPECT_EQ(transport.connectCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(transport.publishCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(hal.network.disconnectCount, static_cast<std::size_t>(1U));
    EXPECT_TRUE(hal.sleep.sleepCalled);
}

TEST_CASE(NodeRunnerFailsafe, ZeroWifiTimeout_ImmediateSleep) {
    water_core_test::MockHalBundle hal;
    water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();
    cfg.wifiConnectTimeoutMs = 0U;

    for (int i = 0; i < 5; ++i) {
        hal.uart.pushRxBytes(makeSensorFrame(600U));
    }
    seedHealthyFuelGauge(hal.i2c);

    water_core::NodeRunner runner(
        cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
    const auto res = runner.runWakeCycle();

    EXPECT_TRUE(res.wifiTimedOut);
    EXPECT_FALSE(res.wifiConnected);
    EXPECT_EQ(hal.network.connectCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(transport.connectCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(hal.network.disconnectCount, static_cast<std::size_t>(1U));
    EXPECT_TRUE(hal.sleep.sleepCalled);
}

TEST_CASE(NodeRunnerFailsafe, TransportFailure_StillDisconnectsAndSleeps) {
    water_core_test::MockHalBundle hal;
    water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();

    for (int i = 0; i < 5; ++i) {
        hal.uart.pushRxBytes(makeSensorFrame(600U));
    }
    seedHealthyFuelGauge(hal.i2c);
    transport.connectResult = false;

    water_core::NodeRunner runner(
        cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
    const auto res = runner.runWakeCycle();

    EXPECT_TRUE(res.wifiConnected);
    EXPECT_FALSE(res.transportConnected);
    EXPECT_FALSE(res.telemetryPublished);
    EXPECT_EQ(transport.publishCount, static_cast<std::size_t>(0U));
    EXPECT_EQ(hal.network.disconnectCount, static_cast<std::size_t>(1U));
    EXPECT_TRUE(hal.sleep.sleepCalled);
}

TEST_CASE(NodeRunnerFailsafe, SensorAndFuelGaugeFaults_StillReportAndSleep) {
    // Case 1: UART timeout, MAX17048 healthy & low battery (12% -> 1800s sleep)
    {
        water_core_test::MockHalBundle hal;
        water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
        water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();
        cfg.uart.frameTimeoutMs = 100U;
        cfg.uart.totalAcquisitionTimeoutMs = 300U;

        seedHealthyFuelGauge(hal.i2c, 0xAA00U, 0x0C00U);  // 3.40V, 12%

        water_core::NodeRunner runner(
            cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
        const auto res = runner.runWakeCycle();

        EXPECT_FALSE(res.sensor.valid);
        EXPECT_TRUE(res.batteryValid);
        EXPECT_TRUE(res.alerts.sensorFault);
        EXPECT_TRUE(res.alerts.lowBattery);
        EXPECT_FALSE(res.alerts.lowWater);
        EXPECT_TRUE(res.telemetryPublished);
        EXPECT_EQ(hal.sleep.lastDurationUs, 1800000000ULL);
    }

    // Case 2: UART healthy, MAX17048 I2C NACK -> SENSOR_FAULT_FUEL_GAUGE_I2C
    {
        water_core_test::MockHalBundle hal;
        water_core_test::MockTransport transport(&hal.recorder, &hal.clock);
        water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();

        for (int i = 0; i < 5; ++i) {
            hal.uart.pushRxBytes(makeSensorFrame(600U));
        }
        hal.i2c.failAll = true;

        water_core::NodeRunner runner(
            cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, transport);
        const auto res = runner.runWakeCycle();

        EXPECT_TRUE(res.sensor.valid);
        EXPECT_FALSE(res.batteryValid);
        EXPECT_TRUE(res.alerts.sensorFault);
        EXPECT_FALSE(res.alerts.lowBattery);
        EXPECT_TRUE(res.telemetryPublished);
        EXPECT_NE((transport.lastReading.sensorStatusMask & water_core::SENSOR_FAULT_FUEL_GAUGE_I2C), 0);
        EXPECT_EQ(hal.sleep.lastDurationUs, 600000000ULL);
    }
}

TEST_CASE(NodeRunnerFailsafe, CustomTransportAbstractionSwap) {
    class CustomWebAppTransport final : public water_core::ITelemetryTransport {
    public:
        bool published = false;
        water_core::TelemetryReading captured{};

        bool connect(std::uint32_t timeoutMs) override {
            (void)timeoutMs;
            return true;
        }
        bool publish(const water_core::TelemetryReading& reading,
                     const water_core::AlertFlags& alerts) override {
            (void)alerts;
            published = true;
            captured = reading;
            return true;
        }
        void disconnect() override {}
    };

    water_core_test::MockHalBundle hal;
    CustomWebAppTransport customWebTx;
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();

    for (int i = 0; i < 5; ++i) {
        hal.uart.pushRxBytes(makeSensorFrame(900U));  // 90 cm = 75%
    }
    seedHealthyFuelGauge(hal.i2c);

    water_core::NodeRunner runner(
        cfg, hal.gpio, hal.uart, hal.i2c, hal.clock, hal.network, hal.sleep, customWebTx);
    const auto res = runner.runWakeCycle();

    EXPECT_TRUE(res.telemetryPublished);
    EXPECT_TRUE(customWebTx.published);
    EXPECT_NEAR(customWebTx.captured.fillPercent, 75.0f, 0.05f);
}
