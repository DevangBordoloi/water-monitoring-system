#pragma once

#include <algorithm>
#include <cstdint>
#include <string>
#include <vector>

#include "ContractAdapter.h"
#include "E2eHalMocks.h"

namespace e2e_mocks {

class E2eWebAppTransport : public e2e_contract::ITelemetryTransport {
public:
    E2eWebAppTransport(EventLog& log, E2eClock& clock, std::string tag = "webapp")
        : log_(log), clock_(clock), tag_(std::move(tag)) {}

    bool connectOk = true;
    uint32_t connectLatencyMs = 150;
    bool publishOk = true;

    bool connect(uint32_t timeoutMs) override {
        connectCalls_++;
        lastRequestedTimeoutMs_ = timeoutMs;
        const uint32_t waitMs = std::min(connectLatencyMs, timeoutMs);
        clock_.advance(waitMs);
        if (connectOk && connectLatencyMs <= timeoutMs) {
            connected_ = true;
            log_.record(clock_.now(), tag_, "connect_ok", timeoutMs, waitMs);
            return true;
        }
        connected_ = false;
        log_.record(clock_.now(), tag_, "connect_fail", timeoutMs, waitMs);
        return false;
    }

    bool publish(const e2e_contract::TelemetryReading& reading,
                 const e2e_contract::AlertFlags& alerts) override {
        publishCalls_++;
        lastReading_ = reading;
        lastAlerts_ = alerts;
        log_.record(clock_.now(), tag_, publishOk ? "publish_ok" : "publish_fail",
                    static_cast<int64_t>(reading.fillPercent * 100.0f),
                    static_cast<int64_t>(reading.sensorStatusMask));
        return publishOk;
    }

    void disconnect() override {
        connected_ = false;
        disconnectCalls_++;
        log_.record(clock_.now(), tag_, "disconnect", 0, 0);
    }

    int connectCalls() const { return connectCalls_; }
    int publishCalls() const { return publishCalls_; }
    int disconnectCalls() const { return disconnectCalls_; }
    uint32_t lastRequestedTimeoutMs() const { return lastRequestedTimeoutMs_; }
    const e2e_contract::TelemetryReading& lastReading() const { return lastReading_; }
    const e2e_contract::AlertFlags& lastAlerts() const { return lastAlerts_; }
    const std::string& tag() const { return tag_; }

private:
    EventLog& log_;
    E2eClock& clock_;
    std::string tag_;
    bool connected_ = false;
    int connectCalls_ = 0;
    int publishCalls_ = 0;
    int disconnectCalls_ = 0;
    uint32_t lastRequestedTimeoutMs_ = 0;
    e2e_contract::TelemetryReading lastReading_{};
    e2e_contract::AlertFlags lastAlerts_{};
};

class AltWebAppTransport : public E2eWebAppTransport {
public:
    AltWebAppTransport(EventLog& log, E2eClock& clock)
        : E2eWebAppTransport(log, clock, "alt_webapp") {}
};

} // namespace e2e_mocks
