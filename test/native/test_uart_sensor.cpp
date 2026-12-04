#include "MockHal.h"
#include "TestHarness.h"
#include "water_core/UartWaterSensor.h"

#include <cmath>
#include <limits>
#include <vector>

namespace {

std::vector<std::uint8_t> makeDefaultFrame(std::uint16_t rawMm) {
    const std::uint8_t h = static_cast<std::uint8_t>((rawMm >> 8U) & 0xFFU);
    const std::uint8_t l = static_cast<std::uint8_t>(rawMm & 0xFFU);
    const std::uint8_t sum = static_cast<std::uint8_t>(0xFFU + h + l);
    return {0xFFU, h, l, sum};
}

}  // namespace

TEST_CASE(UartSensor, ValidDefaultFrame_0xFF) {
    water_core_test::MockHalBundle hal;
    water_core::UartProtocolConfig cfg{};

    for (int i = 0; i < 5; ++i) {
        hal.uart.pushRxBytes(makeDefaultFrame(1234U));
    }

    water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
    const water_core::SensorReading reading = sensor.readReading();

    EXPECT_TRUE(reading.valid);
    EXPECT_NEAR(reading.distanceCm, 123.4f, 0.01f);
    EXPECT_EQ(reading.validFrames, 5U);
    EXPECT_EQ(reading.retainedSamples, 5U);
    EXPECT_EQ(reading.statusMask, water_core::SENSOR_STATUS_OK);
}

TEST_CASE(UartSensor, CustomProtocol_2ByteHeaderXorAndNone) {
    // Part A: 2-byte header, LittleEndian 2-byte payload, XOR checksum excluding header
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.headerByte0 = 0xAAU;
        cfg.headerByte1 = 0x55U;
        cfg.headerLength = 2U;
        cfg.frameLength = 5U;
        cfg.payloadOffset = 2U;
        cfg.payloadLength = 2U;
        cfg.payloadEndianness = water_core::Endianness::LittleEndian;
        cfg.checksumMode = water_core::ChecksumMode::Xor;
        cfg.checksumIndex = 4U;
        cfg.checksumIncludesHeader = false;
        cfg.sampleCount = 3U;
        cfg.minValidSamples = 3U;
        cfg.maxSampleAttempts = 5U;

        // 1500 mm = 0x05DC -> little endian [0xDC, 0x05], xor = 0xD9
        for (int i = 0; i < 3; ++i) {
            hal.uart.pushRxBytes({0xAAU, 0x55U, 0xDCU, 0x05U, 0xD9U});
        }

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const water_core::SensorReading reading = sensor.readReading();

        EXPECT_TRUE(reading.valid);
        EXPECT_NEAR(reading.distanceCm, 150.0f, 0.01f);
        EXPECT_EQ(reading.statusMask, water_core::SENSOR_STATUS_OK);
    }

    // Part B: 0-byte header, 1-byte payload, ChecksumMode::None, pollCommand TX
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.headerLength = 0U;
        cfg.frameLength = 1U;
        cfg.payloadOffset = 0U;
        cfg.payloadLength = 1U;
        cfg.checksumMode = water_core::ChecksumMode::None;
        cfg.rawToMmScale = 10.0f;  // raw is in cm
        cfg.pollCommand = {{0x55U, 0x01U, 0U, 0U, 0U, 0U, 0U, 0U}};
        cfg.pollCommandLength = 2U;
        cfg.sampleCount = 3U;
        cfg.minValidSamples = 3U;

        hal.uart.pushRxBytes({42U, 44U, 43U});

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const water_core::SensorReading reading = sensor.readReading();

        EXPECT_TRUE(reading.valid);
        EXPECT_NEAR(reading.distanceCm, 43.0f, 0.01f);
        EXPECT_EQ(hal.uart.txHistory.size(), static_cast<std::size_t>(6U));
        EXPECT_EQ(hal.uart.txHistory[0], 0x55U);
        EXPECT_EQ(hal.uart.txHistory[1], 0x01U);
    }
}

TEST_CASE(UartSensor, SlidingWindowResync_GarbageAndSpuriousHeader) {
    water_core_test::MockHalBundle hal;
    water_core::UartProtocolConfig cfg{};
    cfg.sampleCount = 3U;
    cfg.minValidSamples = 3U;
    cfg.maxSampleAttempts = 5U;

    // Leading garbage + spurious 0xFF immediately followed by valid frame [0xFF, 0x04, 0xD2, SUM]
    hal.uart.pushRxBytes({0x00U, 0x13U, 0xFEU, 0xFFU});
    hal.uart.pushRxBytes(makeDefaultFrame(1234U));
    hal.uart.pushRxBytes(makeDefaultFrame(1236U));
    hal.uart.pushRxBytes(makeDefaultFrame(1235U));

    water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
    const water_core::SensorReading reading = sensor.readReading();

    EXPECT_TRUE(reading.valid);
    EXPECT_NEAR(reading.distanceCm, 123.5f, 0.01f);
    EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_CHECKSUM_ERR), 0);
    EXPECT_GE(reading.checksumErrors, 1U);
}

TEST_CASE(UartSensor, BadChecksumAllFramesRejected) {
    water_core_test::MockHalBundle hal;
    water_core::UartProtocolConfig cfg{};
    cfg.sampleCount = 5U;
    cfg.minValidSamples = 3U;
    cfg.maxSampleAttempts = 5U;

    for (int i = 0; i < 5; ++i) {
        auto frame = makeDefaultFrame(1000U);
        frame[3] ^= 0x55U;  // Corrupt checksum
        hal.uart.pushRxBytes(frame);
    }

    water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
    const water_core::SensorReading reading = sensor.readReading();

    EXPECT_FALSE(reading.valid);
    EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_CHECKSUM_ERR), 0);
    EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_INSUFFICIENT_SAMPLES), 0);
}

TEST_CASE(UartSensor, TruncatedFrameAndGarbageTerminationGuards) {
    // Truncated mid-frame timeout
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.byteTimeoutMs = 50U;
        cfg.frameTimeoutMs = 150U;
        cfg.totalAcquisitionTimeoutMs = 500U;
        cfg.sampleCount = 3U;
        cfg.minValidSamples = 3U;
        cfg.maxSampleAttempts = 3U;

        hal.uart.pushRxBytes({0xFFU, 0x04U});

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const water_core::SensorReading reading = sensor.readReading();

        EXPECT_FALSE(reading.valid);
        EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_TIMEOUT), 0);
        EXPECT_LE(hal.clock.millis(), 650U);
    }

    // Continuous 100% garbage bytes + non-advancing mock zero-reads (4-layer loop guards)
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.byteTimeoutMs = 10U;
        cfg.frameTimeoutMs = 100U;
        cfg.totalAcquisitionTimeoutMs = 300U;
        cfg.sampleCount = 3U;
        cfg.minValidSamples = 3U;
        cfg.maxSampleAttempts = 3U;

        std::vector<std::uint8_t> garbage(500U, 0xAAU);
        hal.uart.pushRxBytes(garbage);
        hal.uart.advanceClockOnEmptyRead = false;  // Exercise kMaxZeroReads even if clock stalls

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const water_core::SensorReading reading = sensor.readReading();

        EXPECT_FALSE(reading.valid);
        EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_TIMEOUT), 0);
    }
}

TEST_CASE(UartSensor, OutlierRejectionAndMedian5) {
    water_core_test::MockHalBundle hal;
    water_core::UartProtocolConfig cfg{};
    cfg.sampleCount = 5U;
    cfg.minValidSamples = 3U;
    cfg.outlierThresholdCm = 15.0f;
    cfg.maxValidDistanceCm = 600.0f;

    // 100.0, 102.0, 500.0 (outlier), 101.0, 101.5 cm
    hal.uart.pushRxBytes(makeDefaultFrame(1000U));
    hal.uart.pushRxBytes(makeDefaultFrame(1020U));
    hal.uart.pushRxBytes(makeDefaultFrame(5000U));
    hal.uart.pushRxBytes(makeDefaultFrame(1010U));
    hal.uart.pushRxBytes(makeDefaultFrame(1015U));

    water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
    const water_core::SensorReading reading = sensor.readReading();

    EXPECT_TRUE(reading.valid);
    EXPECT_EQ(reading.validFrames, 5U);
    EXPECT_EQ(reading.retainedSamples, 4U);
    // Median of {100.0, 101.0, 101.5, 102.0} = (101.0 + 101.5) / 2 = 101.25 cm
    EXPECT_NEAR(reading.distanceCm, 101.25f, 0.01f);
}

TEST_CASE(UartSensor, HighVarianceRejected) {
    water_core_test::MockHalBundle hal;
    water_core::UartProtocolConfig cfg{};
    cfg.sampleCount = 5U;
    cfg.minValidSamples = 3U;
    cfg.outlierThresholdCm = 15.0f;

    // 10, 50, 100, 150, 200 cm -> only 100 cm within +-15 cm of median
    hal.uart.pushRxBytes(makeDefaultFrame(100U));
    hal.uart.pushRxBytes(makeDefaultFrame(500U));
    hal.uart.pushRxBytes(makeDefaultFrame(1000U));
    hal.uart.pushRxBytes(makeDefaultFrame(1500U));
    hal.uart.pushRxBytes(makeDefaultFrame(2000U));

    water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
    const water_core::SensorReading reading = sensor.readReading();

    EXPECT_FALSE(reading.valid);
    EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_HIGH_VARIANCE), 0);
    EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_INSUFFICIENT_SAMPLES), 0);
}

TEST_CASE(UartSensor, OutOfRangeAndInvalidConfig) {
    // Out-of-range distance rejection
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.minValidDistanceCm = 5.0f;
        cfg.maxValidDistanceCm = 300.0f;
        cfg.sampleCount = 3U;
        cfg.minValidSamples = 2U;
        cfg.maxSampleAttempts = 3U;

        hal.uart.pushRxBytes(makeDefaultFrame(4500U));  // 450 cm > 300 cm
        hal.uart.pushRxBytes(makeDefaultFrame(20U));    // 2 cm < 5 cm
        hal.uart.pushRxBytes(makeDefaultFrame(1000U));  // 100 cm valid (only 1 < 2)

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const water_core::SensorReading reading = sensor.readReading();

        EXPECT_FALSE(reading.valid);
        EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_OUT_OF_RANGE), 0);
        EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_INSUFFICIENT_SAMPLES), 0);
    }

    // Invalid config: overlapping checksum and payload
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.checksumIndex = 1U;  // Overlaps payloadOffset=1, payloadLength=2

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const water_core::SensorReading reading = sensor.readReading();

        EXPECT_FALSE(reading.valid);
        EXPECT_EQ(reading.statusMask, water_core::SENSOR_FAULT_INVALID_CONFIG);
    }
}

TEST_CASE(UartSensor, ConfigValidation_HeaderOverlapAndChecksumBeforePayloadRejected) {
    // 1. Payload overlaps 2-byte header (payloadOffset < headerLength)
    {
        water_core::UartProtocolConfig cfg{};
        cfg.headerLength = 2U;
        cfg.payloadOffset = 0U;
        cfg.payloadLength = 2U;
        cfg.frameLength = 4U;
        cfg.checksumIndex = 3U;
        EXPECT_FALSE(water_core::UartWaterSensor::isConfigValid(cfg));

        water_core_test::MockHalBundle hal;
        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const auto reading = sensor.readReading();
        EXPECT_FALSE(reading.valid);
        EXPECT_EQ(reading.statusMask, water_core::SENSOR_FAULT_INVALID_CONFIG);
    }

    // 2. Payload partially overlaps 2-byte header even with ChecksumMode::None
    {
        water_core::UartProtocolConfig cfg{};
        cfg.headerLength = 2U;
        cfg.payloadOffset = 1U;
        cfg.payloadLength = 2U;
        cfg.frameLength = 4U;
        cfg.checksumMode = water_core::ChecksumMode::None;
        EXPECT_FALSE(water_core::UartWaterSensor::isConfigValid(cfg));
    }

    // 3. Checksum overlaps 2-byte header (checksumIndex < headerLength)
    {
        water_core::UartProtocolConfig cfg{};
        cfg.headerLength = 2U;
        cfg.payloadOffset = 2U;
        cfg.payloadLength = 2U;
        cfg.frameLength = 4U;
        cfg.checksumMode = water_core::ChecksumMode::Sum8;
        cfg.checksumIndex = 1U;
        cfg.checksumIncludesHeader = true;
        EXPECT_FALSE(water_core::UartWaterSensor::isConfigValid(cfg));
    }

    // 4. Checksum placed before payload (skips payload bytes)
    {
        water_core::UartProtocolConfig cfg{};
        cfg.headerLength = 1U;
        cfg.checksumIndex = 1U;
        cfg.checksumIncludesHeader = true;
        cfg.payloadOffset = 2U;
        cfg.payloadLength = 2U;
        cfg.frameLength = 4U;
        EXPECT_FALSE(water_core::UartWaterSensor::isConfigValid(cfg));
    }

    // 5. Valid trailing checksum after 2-byte header and 2-byte payload still accepted
    {
        water_core::UartProtocolConfig cfg{};
        cfg.headerLength = 2U;
        cfg.payloadOffset = 2U;
        cfg.payloadLength = 2U;
        cfg.frameLength = 5U;
        cfg.checksumIndex = 4U;
        cfg.checksumIncludesHeader = true;
        EXPECT_TRUE(water_core::UartWaterSensor::isConfigValid(cfg));
    }
}

TEST_CASE(UartSensor, ExactDeadlineFramePreserved_AndBadChecksumAtDeadlineTimesOut) {
    // Part A: 4-byte frame finishes arriving at exact frameDeadlineMs (4 * 25ms == 100ms)
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.byteTimeoutMs = 100U;
        cfg.frameTimeoutMs = 100U;
        cfg.totalAcquisitionTimeoutMs = 1000U;
        cfg.sampleCount = 1U;
        cfg.minValidSamples = 1U;
        cfg.maxSampleAttempts = 1U;

        hal.uart.maxBytesPerRead = 1U;
        hal.uart.byteStepMs = 25U;
        hal.uart.pushRxBytes(makeDefaultFrame(1234U));

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const auto reading = sensor.readReading();

        EXPECT_TRUE(reading.valid);
        EXPECT_NEAR(reading.distanceCm, 123.4f, 0.01f);
        EXPECT_EQ(reading.statusMask, water_core::SENSOR_STATUS_OK);
        EXPECT_EQ(hal.clock.millis(), 100U);
    }

    // Part B: Multiple back-to-back frames already buffered complete within tight frameTimeoutMs
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.frameTimeoutMs = 50U;
        cfg.totalAcquisitionTimeoutMs = 500U;
        cfg.sampleCount = 2U;
        cfg.minValidSamples = 2U;
        cfg.maxSampleAttempts = 2U;

        // First readBytes pulls all 8 bytes in 50ms (exact frameTimeoutMs for frame 1)
        // Frame 2 is already sitting in rxBuf_ at t=50ms when frame 2 starts with deadline 100ms
        hal.uart.maxBytesPerRead = 8U;
        hal.uart.byteStepMs = 0U;
        hal.uart.pushRxBytes(makeDefaultFrame(1000U));
        hal.uart.pushRxBytes(makeDefaultFrame(1020U));

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const auto reading = sensor.readReading();

        EXPECT_TRUE(reading.valid);
        EXPECT_NEAR(reading.distanceCm, 101.0f, 0.01f);
        EXPECT_EQ(reading.validFrames, 2U);
    }

    // Part C: Frame arriving at exact deadline with bad checksum slides 1 byte -> rxLen_ < frameLength -> Timeout
    {
        water_core_test::MockHalBundle hal;
        water_core::UartProtocolConfig cfg{};
        cfg.byteTimeoutMs = 100U;
        cfg.frameTimeoutMs = 100U;
        cfg.totalAcquisitionTimeoutMs = 1000U;
        cfg.sampleCount = 1U;
        cfg.minValidSamples = 1U;
        cfg.maxSampleAttempts = 1U;

        auto badFrame = makeDefaultFrame(1234U);
        badFrame[3] ^= 0x55U;
        hal.uart.maxBytesPerRead = 1U;
        hal.uart.byteStepMs = 25U;
        hal.uart.pushRxBytes(badFrame);

        water_core::UartWaterSensor sensor(cfg, hal.uart, hal.clock);
        const auto reading = sensor.readReading();

        EXPECT_FALSE(reading.valid);
        EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_CHECKSUM_ERR), 0);
        EXPECT_NE((reading.statusMask & water_core::SENSOR_FAULT_TIMEOUT), 0);
    }
}

TEST_CASE(UartSensor, FilterAndMedian_LargeFiniteFloatsNoOverflow) {
    // 4 identical values > FLT_MAX / 2 with outlier rejection enabled
    {
        const float samples[4] = {3.0e38f, 3.0e38f, 3.0e38f, 3.0e38f};
        float medianCm = 0.0f;
        std::size_t retained = 0U;
        bool highVariance = false;

        const bool ok = water_core::UartWaterSensor::filterAndMedian(
            samples, 4U, 3U, 15.0f, medianCm, retained, highVariance);

        EXPECT_TRUE(ok);
        EXPECT_FALSE(highVariance);
        EXPECT_EQ(retained, static_cast<std::size_t>(4U));
        EXPECT_TRUE(std::isfinite(medianCm));
        EXPECT_NEAR(medianCm, 3.0e38f, 1.0e33);
    }

    // 4 identical values > FLT_MAX / 2 with outlier rejection disabled
    {
        const float samples[4] = {3.0e38f, 3.0e38f, 3.0e38f, 3.0e38f};
        float medianCm = 0.0f;
        std::size_t retained = 0U;
        bool highVariance = false;

        const bool ok = water_core::UartWaterSensor::filterAndMedian(
            samples, 4U, 3U, 0.0f, medianCm, retained, highVariance);

        EXPECT_TRUE(ok);
        EXPECT_FALSE(highVariance);
        EXPECT_EQ(retained, static_cast<std::size_t>(4U));
        EXPECT_TRUE(std::isfinite(medianCm));
        EXPECT_NEAR(medianCm, 3.0e38f, 1.0e33);
    }

    // FLT_MAX identical samples
    {
        const float maxF = (std::numeric_limits<float>::max)();
        const float samples[4] = {maxF, maxF, maxF, maxF};
        float medianCm = 0.0f;
        std::size_t retained = 0U;
        bool highVariance = false;

        const bool ok = water_core::UartWaterSensor::filterAndMedian(
            samples, 4U, 2U, 10.0f, medianCm, retained, highVariance);

        EXPECT_TRUE(ok);
        EXPECT_TRUE(std::isfinite(medianCm));
        EXPECT_EQ(retained, static_cast<std::size_t>(4U));
    }
}
