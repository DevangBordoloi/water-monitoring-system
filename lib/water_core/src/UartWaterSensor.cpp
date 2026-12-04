#include "water_core/UartWaterSensor.h"

#include <algorithm>
#include <cmath>
#include <cstring>

namespace water_core {

namespace {

bool timeReached(std::uint32_t nowMs, std::uint32_t deadlineMs) {
    return static_cast<std::int32_t>(nowMs - deadlineMs) >= 0;
}

std::uint32_t remainingUntil(std::uint32_t nowMs, std::uint32_t deadlineMs) {
    const std::int32_t diff = static_cast<std::int32_t>(deadlineMs - nowMs);
    return (diff > 0) ? static_cast<std::uint32_t>(diff) : 0U;
}

std::uint8_t saturatingInc(std::uint8_t val) {
    return (val < 255U) ? static_cast<std::uint8_t>(val + 1U) : val;
}

}  // namespace

UartWaterSensor::UartWaterSensor(const UartProtocolConfig& config, IUartPort& uart, IClock& clock)
    : config_(config), uart_(uart), clock_(clock) {}

bool UartWaterSensor::isConfigValid(const UartProtocolConfig& cfg) {
    if (cfg.headerLength > 2U) {
        return false;
    }
    if (cfg.frameLength == 0U || cfg.frameLength > kMaxFrameBytes) {
        return false;
    }
    if (static_cast<std::size_t>(cfg.headerLength) > cfg.frameLength) {
        return false;
    }
    if (cfg.payloadLength != 1U && cfg.payloadLength != 2U && cfg.payloadLength != 4U) {
        return false;
    }
    if (cfg.payloadOffset < static_cast<std::size_t>(cfg.headerLength)) {
        return false;
    }
    if (cfg.payloadOffset > cfg.frameLength ||
        (cfg.frameLength - cfg.payloadOffset) < cfg.payloadLength) {
        return false;
    }
    if (cfg.checksumMode != ChecksumMode::None) {
        const std::size_t payloadEnd = cfg.payloadOffset + cfg.payloadLength;
        if (cfg.checksumIndex >= cfg.frameLength ||
            cfg.checksumIndex == 0U ||
            cfg.checksumIndex < static_cast<std::size_t>(cfg.headerLength) ||
            cfg.checksumIndex < payloadEnd) {
            return false;
        }
        if (!cfg.checksumIncludesHeader &&
            cfg.checksumIndex <= static_cast<std::size_t>(cfg.headerLength)) {
            return false;
        }
    }
    if (cfg.sampleCount == 0U || cfg.sampleCount > kMaxSamples) {
        return false;
    }
    if (cfg.minValidSamples == 0U || cfg.minValidSamples > cfg.sampleCount) {
        return false;
    }
    if (cfg.pollCommandLength > cfg.pollCommand.size()) {
        return false;
    }
    if (!std::isfinite(cfg.rawToMmScale) || cfg.rawToMmScale <= 0.0f) {
        return false;
    }
    if (!std::isfinite(cfg.rawOffsetMm)) {
        return false;
    }
    if (!std::isfinite(cfg.minValidDistanceCm) ||
        !std::isfinite(cfg.maxValidDistanceCm) ||
        cfg.minValidDistanceCm > cfg.maxValidDistanceCm) {
        return false;
    }
    if (!std::isfinite(cfg.outlierThresholdCm)) {
        return false;
    }
    return true;
}

std::uint8_t UartWaterSensor::computeChecksum(const std::uint8_t* frame,
                                              std::size_t startIdx,
                                              std::size_t endExclusiveIdx,
                                              ChecksumMode mode) {
    if (frame == nullptr || startIdx >= endExclusiveIdx || mode == ChecksumMode::None) {
        return 0U;
    }

    std::uint8_t acc = 0U;
    if (mode == ChecksumMode::Sum8) {
        for (std::size_t i = startIdx; i < endExclusiveIdx; ++i) {
            acc = static_cast<std::uint8_t>(acc + frame[i]);
        }
    } else if (mode == ChecksumMode::Xor) {
        for (std::size_t i = startIdx; i < endExclusiveIdx; ++i) {
            acc = static_cast<std::uint8_t>(acc ^ frame[i]);
        }
    }
    return acc;
}

float UartWaterSensor::extractDistanceCm(const std::uint8_t* frame, const UartProtocolConfig& cfg) {
    if (frame == nullptr) {
        return 0.0f;
    }

    std::uint32_t raw = 0U;
    if (cfg.payloadEndianness == Endianness::BigEndian) {
        for (std::size_t i = 0U; i < cfg.payloadLength; ++i) {
            raw = (raw << 8U) | static_cast<std::uint32_t>(frame[cfg.payloadOffset + i]);
        }
    } else {
        for (std::size_t i = cfg.payloadLength; i > 0U; --i) {
            raw = (raw << 8U) | static_cast<std::uint32_t>(frame[cfg.payloadOffset + (i - 1U)]);
        }
    }

    const double mm = static_cast<double>(raw) * static_cast<double>(cfg.rawToMmScale) +
                      static_cast<double>(cfg.rawOffsetMm);
    return static_cast<float>(mm * 0.1);
}

bool UartWaterSensor::filterAndMedian(const float* samples,
                                      std::size_t count,
                                      std::size_t minValidSamples,
                                      float outlierThresholdCm,
                                      float& outMedianCm,
                                      std::size_t& outRetainedCount,
                                      bool& outHighVariance) {
    outMedianCm = 0.0f;
    outRetainedCount = 0U;
    outHighVariance = false;

    if (samples == nullptr || count == 0U || minValidSamples == 0U) {
        return false;
    }

    std::array<float, kMaxSamples> sorted{};
    std::size_t n = 0U;
    const std::size_t cappedCount = std::min(count, kMaxSamples);
    for (std::size_t i = 0U; i < cappedCount; ++i) {
        if (std::isfinite(samples[i])) {
            sorted[n++] = samples[i];
        }
    }

    if (n < minValidSamples) {
        return false;
    }

    std::sort(sorted.begin(), sorted.begin() + static_cast<std::ptrdiff_t>(n));

    const float initialMedian = (n % 2U == 1U)
        ? sorted[n / 2U]
        : static_cast<float>(0.5 * (static_cast<double>(sorted[(n / 2U) - 1U]) +
                                    static_cast<double>(sorted[n / 2U])));

    if (outlierThresholdCm > 0.0f) {
        std::array<float, kMaxSamples> retained{};
        std::size_t retainedCount = 0U;
        for (std::size_t i = 0U; i < n; ++i) {
            const double diff =
                std::fabs(static_cast<double>(sorted[i]) - static_cast<double>(initialMedian));
            if (diff <= static_cast<double>(outlierThresholdCm)) {
                retained[retainedCount++] = sorted[i];
            }
        }
        outRetainedCount = retainedCount;
        if (retainedCount < minValidSamples) {
            outHighVariance = true;
            return false;
        }
        outMedianCm = (retainedCount % 2U == 1U)
            ? retained[retainedCount / 2U]
            : static_cast<float>(0.5 * (static_cast<double>(retained[(retainedCount / 2U) - 1U]) +
                                        static_cast<double>(retained[retainedCount / 2U])));
        return true;
    }

    outRetainedCount = n;
    outMedianCm = initialMedian;
    return true;
}

void UartWaterSensor::discardFrontBytes(std::size_t count) {
    if (count == 0U || rxLen_ == 0U) {
        return;
    }
    if (count >= rxLen_) {
        rxLen_ = 0U;
        return;
    }
    const std::size_t remaining = rxLen_ - count;
    std::memmove(rxBuf_.data(), rxBuf_.data() + count, remaining);
    rxLen_ = remaining;
}

UartWaterSensor::FrameResult UartWaterSensor::readSingleFrame(
    std::uint32_t acquisitionDeadlineMs,
    float& outDistanceCm,
    std::uint16_t& statusMask,
    std::uint8_t& checksumErrors,
    std::uint8_t& outOfRangeErrors) {
    constexpr std::size_t kMaxZeroReads = 3U;
    const std::size_t maxSyncIterations = config_.frameLength * 16U;

    const std::uint32_t startMs = clock_.millis();
    const std::uint32_t frameDeadlineMs = startMs + config_.frameTimeoutMs;

    std::size_t syncIterations = 0U;
    std::size_t zeroReads = 0U;

    while (true) {
        if (syncIterations >= maxSyncIterations) {
            rxLen_ = 0U;
            return FrameResult::Timeout;
        }

        const std::uint32_t nowMs = clock_.millis();
        if (rxLen_ < config_.frameLength &&
            (timeReached(nowMs, frameDeadlineMs) ||
             timeReached(nowMs, acquisitionDeadlineMs))) {
            rxLen_ = 0U;
            return FrameResult::Timeout;
        }

        if (rxLen_ >= static_cast<std::size_t>(config_.headerLength)) {
            bool headerMatch = true;
            if (config_.headerLength >= 1U && rxBuf_[0] != config_.headerByte0) {
                headerMatch = false;
            }
            if (headerMatch && config_.headerLength >= 2U && rxBuf_[1] != config_.headerByte1) {
                headerMatch = false;
            }

            if (!headerMatch) {
                discardFrontBytes(1U);
                ++syncIterations;
                continue;
            }

            if (rxLen_ >= config_.frameLength) {
                bool checksumOk = true;
                if (config_.checksumMode != ChecksumMode::None) {
                    const std::size_t startIdx = config_.checksumIncludesHeader
                        ? 0U
                        : static_cast<std::size_t>(config_.headerLength);
                    const std::uint8_t expected = computeChecksum(
                        rxBuf_.data(), startIdx, config_.checksumIndex, config_.checksumMode);
                    const std::uint8_t actual = rxBuf_[config_.checksumIndex];
                    checksumOk = (expected == actual);
                }

                if (!checksumOk) {
                    statusMask |= SENSOR_FAULT_CHECKSUM_ERR;
                    checksumErrors = saturatingInc(checksumErrors);
                    discardFrontBytes(1U);
                    ++syncIterations;
                    continue;
                }

                const float distCm = extractDistanceCm(rxBuf_.data(), config_);
                discardFrontBytes(config_.frameLength);

                if (!std::isfinite(distCm) ||
                    distCm < config_.minValidDistanceCm ||
                    distCm > config_.maxValidDistanceCm) {
                    statusMask |= SENSOR_FAULT_OUT_OF_RANGE;
                    outOfRangeErrors = saturatingInc(outOfRangeErrors);
                    return FrameResult::OutOfRange;
                }

                outDistanceCm = distCm;
                return FrameResult::Ok;
            }
        }

        if (timeReached(nowMs, frameDeadlineMs) ||
            timeReached(nowMs, acquisitionDeadlineMs)) {
            rxLen_ = 0U;
            return FrameResult::Timeout;
        }

        const std::size_t needed = (rxLen_ < static_cast<std::size_t>(config_.headerLength))
            ? 1U
            : (config_.frameLength - rxLen_);

        const std::uint32_t remFrame = remainingUntil(nowMs, frameDeadlineMs);
        const std::uint32_t remAcq = remainingUntil(nowMs, acquisitionDeadlineMs);
        const std::uint32_t readTimeout = std::min(config_.byteTimeoutMs, std::min(remFrame, remAcq));

        const std::size_t got = uart_.readBytes(rxBuf_.data() + rxLen_, needed, readTimeout);
        if (got == 0U) {
            ++zeroReads;
            if (zeroReads >= kMaxZeroReads) {
                rxLen_ = 0U;
                return FrameResult::Timeout;
            }
        } else {
            zeroReads = 0U;
            rxLen_ += got;
        }
    }
}

SensorReading UartWaterSensor::readReading() {
    SensorReading reading{};
    if (!isConfigValid(config_)) {
        reading.statusMask = SENSOR_FAULT_INVALID_CONFIG;
        reading.valid = false;
        return reading;
    }

    if (config_.flushBeforeSampling) {
        uart_.flushInput();
        rxLen_ = 0U;
    }

    std::array<float, kMaxSamples> samples{};
    std::size_t validCount = 0U;

    const std::uint32_t acqStartMs = clock_.millis();
    const std::uint32_t acqDeadlineMs = acqStartMs + config_.totalAcquisitionTimeoutMs;
    const std::size_t effectiveMaxAttempts = std::max(config_.maxSampleAttempts, config_.sampleCount);

    for (std::size_t attempt = 0U;
         attempt < effectiveMaxAttempts && validCount < config_.sampleCount;
         ++attempt) {
        if (timeReached(clock_.millis(), acqDeadlineMs)) {
            reading.statusMask |= SENSOR_FAULT_TIMEOUT;
            reading.timeoutErrors = saturatingInc(reading.timeoutErrors);
            break;
        }

        if (config_.pollCommandLength > 0U) {
            uart_.writeBytes(config_.pollCommand.data(), config_.pollCommandLength);
        }

        reading.totalAttempts = saturatingInc(reading.totalAttempts);

        float distCm = 0.0f;
        const FrameResult fr = readSingleFrame(
            acqDeadlineMs,
            distCm,
            reading.statusMask,
            reading.checksumErrors,
            reading.outOfRangeErrors);

        if (fr == FrameResult::Ok) {
            samples[validCount++] = distCm;
            reading.validFrames = saturatingInc(reading.validFrames);
        } else if (fr == FrameResult::Timeout) {
            reading.statusMask |= SENSOR_FAULT_TIMEOUT;
            reading.timeoutErrors = saturatingInc(reading.timeoutErrors);
        }
    }

    if (validCount < config_.minValidSamples) {
        reading.statusMask |= SENSOR_FAULT_INSUFFICIENT_SAMPLES;
        reading.valid = false;
        return reading;
    }

    float medianCm = 0.0f;
    std::size_t retainedCount = 0U;
    bool highVariance = false;
    const bool filteredOk = filterAndMedian(
        samples.data(),
        validCount,
        config_.minValidSamples,
        config_.outlierThresholdCm,
        medianCm,
        retainedCount,
        highVariance);

    reading.retainedSamples = static_cast<std::uint8_t>(std::min<std::size_t>(retainedCount, 255U));
    if (!filteredOk) {
        if (highVariance) {
            reading.statusMask |= SENSOR_FAULT_HIGH_VARIANCE;
        }
        reading.statusMask |= SENSOR_FAULT_INSUFFICIENT_SAMPLES;
        reading.valid = false;
        return reading;
    }

    reading.distanceCm = medianCm;
    reading.valid = true;
    return reading;
}

}  // namespace water_core
