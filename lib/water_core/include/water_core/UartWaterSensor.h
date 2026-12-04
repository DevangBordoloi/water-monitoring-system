#ifndef WATER_CORE_UART_WATER_SENSOR_H
#define WATER_CORE_UART_WATER_SENSOR_H

#include <array>
#include <cstddef>
#include <cstdint>

#include "water_core/Config.h"
#include "water_core/HalInterfaces.h"

namespace water_core {

enum SensorStatusBit : std::uint16_t {
    SENSOR_STATUS_OK                  = 0x0000U,
    SENSOR_FAULT_TIMEOUT              = static_cast<std::uint16_t>(1U << 0U),
    SENSOR_FAULT_CHECKSUM_ERR         = static_cast<std::uint16_t>(1U << 1U),
    SENSOR_FAULT_INSUFFICIENT_SAMPLES = static_cast<std::uint16_t>(1U << 2U),
    SENSOR_FAULT_OUT_OF_RANGE         = static_cast<std::uint16_t>(1U << 3U),
    SENSOR_FAULT_HIGH_VARIANCE        = static_cast<std::uint16_t>(1U << 4U),
    SENSOR_FAULT_INVALID_CONFIG       = static_cast<std::uint16_t>(1U << 5U),
    SENSOR_FAULT_FUEL_GAUGE_I2C       = static_cast<std::uint16_t>(1U << 6U),
    SENSOR_FAULT_CALIBRATION_CONFIG   = static_cast<std::uint16_t>(1U << 7U)
};

struct SensorReading {
    bool valid = false;
    float distanceCm = 0.0f;
    std::uint8_t totalAttempts = 0U;
    std::uint8_t validFrames = 0U;
    std::uint8_t retainedSamples = 0U;
    std::uint8_t checksumErrors = 0U;
    std::uint8_t timeoutErrors = 0U;
    std::uint8_t outOfRangeErrors = 0U;
    std::uint16_t statusMask = SENSOR_STATUS_OK;
};

class UartWaterSensor {
public:
    static constexpr std::size_t kMaxFrameBytes = 32U;
    static constexpr std::size_t kMaxSamples = 16U;

    UartWaterSensor(const UartProtocolConfig& config, IUartPort& uart, IClock& clock);

    // Validates protocol configuration bounds before acquisition.
    static bool isConfigValid(const UartProtocolConfig& cfg);

    // Acquires up to sampleCount valid frames, rejects outliers, returns median.
    SensorReading readReading();

    // Computes frame checksum over [startIdx, endExclusiveIdx).
    static std::uint8_t computeChecksum(const std::uint8_t* frame,
                                        std::size_t startIdx,
                                        std::size_t endExclusiveIdx,
                                        ChecksumMode mode);

    // Extracts payload bytes and converts raw integer to centimeters.
    static float extractDistanceCm(const std::uint8_t* frame, const UartProtocolConfig& cfg);

    // Outlier rejection around initial median followed by re-median calculation.
    static bool filterAndMedian(const float* samples,
                                std::size_t count,
                                std::size_t minValidSamples,
                                float outlierThresholdCm,
                                float& outMedianCm,
                                std::size_t& outRetainedCount,
                                bool& outHighVariance);

private:
    enum class FrameResult : std::uint8_t {
        Ok = 0U,
        Timeout = 1U,
        OutOfRange = 2U
    };

    FrameResult readSingleFrame(std::uint32_t acquisitionDeadlineMs,
                                float& outDistanceCm,
                                std::uint16_t& statusMask,
                                std::uint8_t& checksumErrors,
                                std::uint8_t& outOfRangeErrors);

    void discardFrontBytes(std::size_t count);

    const UartProtocolConfig& config_;
    IUartPort& uart_;
    IClock& clock_;

    std::array<std::uint8_t, kMaxFrameBytes> rxBuf_{};
    std::size_t rxLen_ = 0U;
};

}  // namespace water_core

#endif  // WATER_CORE_UART_WATER_SENSOR_H
