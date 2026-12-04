#ifndef WATER_CORE_MOCK_TRANSPORT_H
#define WATER_CORE_MOCK_TRANSPORT_H

#include <cstddef>
#include <cstdint>
#include <vector>

#include "MockHal.h"
#include "water_core/ITelemetryTransport.h"

namespace water_core_test {

class MockTransport : public water_core::ITelemetryTransport {
public:
    explicit MockTransport(EventRecorder* recorder = nullptr, MockClock* clock = nullptr)
        : recorder_(recorder), clock_(clock) {}

    bool connectResult = true;
    bool publishResult = true;
    std::uint32_t connectLatencyMs = 50U;
    std::uint32_t publishLatencyMs = 50U;

    std::size_t connectCount = 0U;
    std::size_t publishCount = 0U;
    std::size_t disconnectCount = 0U;
    std::uint32_t lastConnectTimeoutMs = 0U;
    bool hasPublishedReading = false;
    water_core::TelemetryReading lastReading{};
    water_core::AlertFlags lastAlerts{};
    std::vector<water_core::TelemetryReading> publishedReadings;
    std::vector<water_core::AlertFlags> publishedAlerts;

    bool connect(std::uint32_t timeoutMs) override {
        ++connectCount;
        lastConnectTimeoutMs = timeoutMs;
        if (clock_ != nullptr && connectLatencyMs > 0U) {
            clock_->advanceMs(connectLatencyMs);
        }
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Transport, "tx.connect", -1,
                              static_cast<std::int64_t>(timeoutMs), connectResult);
        }
        return connectResult;
    }

    bool publish(const water_core::TelemetryReading& reading,
                 const water_core::AlertFlags& alerts) override {
        ++publishCount;
        if (clock_ != nullptr && publishLatencyMs > 0U) {
            clock_->advanceMs(publishLatencyMs);
        }
        hasPublishedReading = true;
        lastReading = reading;
        lastAlerts = alerts;
        publishedReadings.push_back(reading);
        publishedAlerts.push_back(alerts);
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Transport, "tx.publish", -1, 0, publishResult);
        }
        return publishResult;
    }

    void disconnect() override {
        ++disconnectCount;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Transport, "tx.disconnect", -1, 0);
        }
    }

private:
    EventRecorder* recorder_ = nullptr;
    MockClock* clock_ = nullptr;
};

}  // namespace water_core_test

#endif  // WATER_CORE_MOCK_TRANSPORT_H
