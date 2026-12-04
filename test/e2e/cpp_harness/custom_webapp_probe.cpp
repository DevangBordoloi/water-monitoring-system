// Tier 4 Scenario 5 standalone consumer binary:
// Demonstrates drop-in replacement of BlynkTransport with a brand-new
// MockRestWebhookTransport : public water_core::ITelemetryTransport
// without any Blynk or Arduino headers.

#define E2E_INCLUDE_NODE_PROFILES 1
#include "ContractAdapter.h"
#include "E2eHalMocks.h"
#include "JsonEmit.h"

#include <iostream>
#include <sstream>
#include <string>
#include <vector>

class MockRestWebhookTransport : public e2e_contract::ITelemetryTransport {
public:
    explicit MockRestWebhookTransport(std::string endpointUrl)
        : endpoint_(std::move(endpointUrl)) {}

    bool connect(uint32_t timeoutMs) override {
        lastTimeoutMs_ = timeoutMs;
        connected_ = true;
        return true;
    }

    bool publish(const e2e_contract::TelemetryReading& reading,
                 const e2e_contract::AlertFlags& alerts) override {
        if (!connected_) {
            return false;
        }
        std::ostringstream oss;
        oss << "{\"endpoint\":\"" << e2e_json::escape(endpoint_) << "\""
            << ",\"depthCm\":" << e2e_json::fmtFloat(reading.depthCm)
            << ",\"fillPercent\":" << e2e_json::fmtFloat(reading.fillPercent)
            << ",\"volumeLiters\":" << e2e_json::fmtFloat(reading.volumeLiters)
            << ",\"batteryVolts\":" << e2e_json::fmtFloat(reading.batteryVolts)
            << ",\"batterySocPct\":" << e2e_json::fmtFloat(reading.batterySocPct)
            << ",\"rssiDbm\":" << reading.rssiDbm
            << ",\"sensorStatusMask\":" << reading.sensorStatusMask
            << ",\"resetReason\":" << static_cast<int>(reading.resetReason)
            << ",\"alerts\":{"
            << "\"lowWater\":" << e2e_json::fmtBool(alerts.lowWater)
            << ",\"tankFull\":" << e2e_json::fmtBool(alerts.tankFull)
            << ",\"lowBattery\":" << e2e_json::fmtBool(alerts.lowBattery)
            << ",\"sensorFault\":" << e2e_json::fmtBool(alerts.sensorFault)
            << "}}";
        payloads_.push_back(oss.str());
        return true;
    }

    void disconnect() override {
        connected_ = false;
    }

    const std::vector<std::string>& payloads() const { return payloads_; }
    uint32_t lastTimeoutMs() const { return lastTimeoutMs_; }

private:
    std::string endpoint_;
    bool connected_ = false;
    uint32_t lastTimeoutMs_ = 0;
    std::vector<std::string> payloads_;
};

static std::vector<uint8_t> makeFrames(uint16_t distMm, int count) {
    std::vector<uint8_t> out;
    const uint8_t hi = static_cast<uint8_t>((distMm >> 8) & 0xFF);
    const uint8_t lo = static_cast<uint8_t>(distMm & 0xFF);
    const uint8_t sum = static_cast<uint8_t>((0xFFu + hi + lo) & 0xFFu);
    for (int i = 0; i < count; ++i) {
        out.push_back(0xFF);
        out.push_back(hi);
        out.push_back(lo);
        out.push_back(sum);
    }
    return out;
}

static std::string nodeIdStr(e2e_contract::NodeId id) {
    return (id == e2e_contract::NodeId::Courtyard) ? "courtyard" : "roof";
}

static std::string runProfile(const e2e_contract::NodeConfig& cfg,
                              const std::string& endpoint,
                              uint16_t rawMm) {
    e2e_mocks::EventLog log;
    e2e_mocks::E2eClock clock(log);
    e2e_mocks::E2eGpioController gpio(log, clock);
    e2e_mocks::E2eUartPort uart(log, clock);
    e2e_mocks::E2eI2cBus i2c(log, clock);
    e2e_mocks::E2eNetworkClient net(log, clock);
    e2e_mocks::E2ePowerSleepController sleepCtrl(log, clock, gpio, uart, net, 1);
    MockRestWebhookTransport webhook(endpoint);

    uart.setStream(makeFrames(rawMm, 5));
    i2c.setReg16(0x36, 0x02, 0xCA00); // ~4.04V
    i2c.setReg16(0x36, 0x04, 0x5200); // 82.0%
    i2c.setReg16(0x36, 0x08, 0x0012);

    e2e_contract::NodeRunner runner(cfg, gpio, uart, i2c, clock, net, sleepCtrl, webhook);
    auto rep = runner.runWakeCycle(1);

    std::ostringstream oss;
    oss << "{\"nodeId\":\"" << nodeIdStr(cfg.nodeId) << "\""
        << ",\"published\":" << e2e_json::fmtBool(rep.telemetryPublished)
        << ",\"enteredDeepSleep\":" << e2e_json::fmtBool(sleepCtrl.snapshot().enteredDeepSleep)
        << ",\"payloadCount\":" << webhook.payloads().size()
        << ",\"payload\":" << (webhook.payloads().empty() ? "null" : webhook.payloads().back())
        << "}";
    return oss.str();
}

int main() {
    auto roof = node_profiles::makeRoofProfile();
    auto courtyard = node_profiles::makeCourtyardProfile();
    std::cout << "{\"roof\":" << runProfile(roof, "https://water.example.com/api/roof", 600)
              << ",\"courtyard\":" << runProfile(courtyard, "https://water.example.com/api/courtyard", 500)
              << "}\n";
    return 0;
}
