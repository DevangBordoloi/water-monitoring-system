#ifndef WATER_CORE_MOCK_HAL_H
#define WATER_CORE_MOCK_HAL_H

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <limits>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include "water_core/HalInterfaces.h"

namespace water_core_test {

enum class HalCategory {
    Gpio,
    Uart,
    I2c,
    Clock,
    Network,
    Sleep,
    Transport
};

struct HalEvent {
    std::uint64_t seq = 0U;
    std::uint32_t timestampMs = 0U;
    HalCategory category = HalCategory::Clock;
    std::string action;
    std::int32_t pinOrAddr = -1;
    std::int64_t value = 0;
    bool success = true;
    std::string detail;
};

class MockClock : public water_core::IClock {
public:
    std::uint32_t nowMs = 0U;

    void attachRecorder(std::vector<HalEvent>* events, std::uint64_t* seqCounter) {
        events_ = events;
        seqCounter_ = seqCounter;
    }

    std::uint32_t millis() const override {
        return nowMs;
    }

    void delayMs(std::uint32_t ms) override {
        nowMs += ms;
        if (events_ != nullptr && seqCounter_ != nullptr) {
            HalEvent ev{};
            ev.seq = ++(*seqCounter_);
            ev.timestampMs = nowMs;
            ev.category = HalCategory::Clock;
            ev.action = "clock.delayMs";
            ev.value = static_cast<std::int64_t>(ms);
            events_->push_back(ev);
        }
    }

    void advanceMs(std::uint32_t ms) {
        nowMs += ms;
    }

private:
    std::vector<HalEvent>* events_ = nullptr;
    std::uint64_t* seqCounter_ = nullptr;
};

class EventRecorder {
public:
    static constexpr std::size_t npos = static_cast<std::size_t>(-1);

    explicit EventRecorder(MockClock* clock = nullptr) : clock_(clock) {
        if (clock_ != nullptr) {
            clock_->attachRecorder(&events_, &seqCounter_);
        }
    }

    void setClock(MockClock* clock) {
        clock_ = clock;
        if (clock_ != nullptr) {
            clock_->attachRecorder(&events_, &seqCounter_);
        }
    }

    void record(HalCategory category,
                const std::string& action,
                std::int32_t pinOrAddr = -1,
                std::int64_t value = 0,
                bool success = true,
                const std::string& detail = "") {
        HalEvent ev{};
        ev.seq = ++seqCounter_;
        ev.timestampMs = (clock_ != nullptr) ? clock_->millis() : 0U;
        ev.category = category;
        ev.action = action;
        ev.pinOrAddr = pinOrAddr;
        ev.value = value;
        ev.success = success;
        ev.detail = detail;
        events_.push_back(ev);
    }

    const std::vector<HalEvent>& events() const { return events_; }

    std::size_t findFirst(HalCategory cat,
                          const std::string& action,
                          std::int32_t pinOrAddr = -1,
                          std::size_t startFrom = 0U) const {
        for (std::size_t i = startFrom; i < events_.size(); ++i) {
            if (events_[i].category == cat &&
                events_[i].action == action &&
                (pinOrAddr == -1 || events_[i].pinOrAddr == pinOrAddr)) {
                return i;
            }
        }
        return npos;
    }

    std::size_t findFirstWithValue(HalCategory cat,
                                   const std::string& action,
                                   std::int32_t pinOrAddr,
                                   std::int64_t value,
                                   std::size_t startFrom = 0U) const {
        for (std::size_t i = startFrom; i < events_.size(); ++i) {
            if (events_[i].category == cat &&
                events_[i].action == action &&
                (pinOrAddr == -1 || events_[i].pinOrAddr == pinOrAddr) &&
                events_[i].value == value) {
                return i;
            }
        }
        return npos;
    }

    bool occursBefore(std::size_t idxA, std::size_t idxB) const {
        return idxA != npos && idxB != npos && idxA < idxB;
    }

    std::size_t count(HalCategory cat, const std::string& action) const {
        std::size_t total = 0U;
        for (const auto& ev : events_) {
            if (ev.category == cat && ev.action == action) {
                ++total;
            }
        }
        return total;
    }

    std::string dump() const {
        std::ostringstream oss;
        for (std::size_t i = 0U; i < events_.size(); ++i) {
            const auto& e = events_[i];
            oss << "[" << i << "] t=" << e.timestampMs << "ms action=" << e.action
                << " pin/addr=" << e.pinOrAddr << " val=" << e.value
                << " ok=" << (e.success ? 1 : 0);
            if (!e.detail.empty()) {
                oss << " (" << e.detail << ")";
            }
            oss << "\n";
        }
        return oss.str();
    }

    void clear() {
        events_.clear();
        seqCounter_ = 0U;
    }

private:
    MockClock* clock_ = nullptr;
    std::vector<HalEvent> events_;
    std::uint64_t seqCounter_ = 0U;
};

class MockGpioController : public water_core::IGpioController {
public:
    enum class PinMode {
        Unconfigured,
        Output,
        InputHighZ
    };

    struct PinState {
        PinMode mode = PinMode::Unconfigured;
        bool high = false;
        bool deepSleepHold = false;
    };

    explicit MockGpioController(EventRecorder* recorder = nullptr)
        : recorder_(recorder) {}

    std::unordered_map<std::uint8_t, PinState> pins;
    bool globalDeepSleepHold = false;

    void configureOutput(std::uint8_t pin, bool initialHigh) override {
        PinState& st = pins[pin];
        st.high = initialHigh;
        st.mode = PinMode::Output;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Gpio, "gpio.configureOutput", pin, initialHigh ? 1 : 0);
        }
    }

    void configureInputHighZ(std::uint8_t pin) override {
        PinState& st = pins[pin];
        st.mode = PinMode::InputHighZ;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Gpio, "gpio.configureInputHighZ", pin, 0);
        }
    }

    void write(std::uint8_t pin, bool high) override {
        PinState& st = pins[pin];
        st.high = high;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Gpio, "gpio.write", pin, high ? 1 : 0);
        }
    }

    void setDeepSleepHold(std::uint8_t pin, bool enable) override {
        pins[pin].deepSleepHold = enable;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Gpio, "gpio.setDeepSleepHold", pin, enable ? 1 : 0);
        }
    }

    void setGlobalDeepSleepHold(bool enable) override {
        globalDeepSleepHold = enable;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Gpio, "gpio.setGlobalDeepSleepHold", -1, enable ? 1 : 0);
        }
    }

private:
    EventRecorder* recorder_ = nullptr;
};

class MockUartPort : public water_core::IUartPort {
public:
    explicit MockUartPort(EventRecorder* recorder = nullptr, MockClock* clock = nullptr)
        : recorder_(recorder), clock_(clock) {}

    bool open = false;
    bool failBegin = false;
    std::uint32_t baud = 0U;
    std::int32_t rxPin = -1;
    std::int32_t txPin = -1;
    std::deque<std::uint8_t> rxQueue;
    std::vector<std::uint8_t> txHistory;
    std::size_t maxBytesPerRead = (std::numeric_limits<std::size_t>::max)();
    bool advanceClockOnEmptyRead = true;
    std::uint32_t byteStepMs = 0U;

    void pushRxBytes(const std::vector<std::uint8_t>& bytes) {
        for (std::uint8_t b : bytes) {
            rxQueue.push_back(b);
        }
    }

    bool begin(std::uint32_t baudRate, std::uint8_t rxP, std::uint8_t txP) override {
        baud = baudRate;
        rxPin = rxP;
        txPin = txP;
        open = !failBegin;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Uart, "uart.begin", -1,
                              static_cast<std::int64_t>(baudRate), open);
        }
        return open;
    }

    void end() override {
        open = false;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Uart, "uart.end", -1, 0);
        }
    }

    void flushInput() override {
        rxQueue.clear();
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Uart, "uart.flushInput", -1, 0);
        }
    }

    std::size_t readBytes(std::uint8_t* buffer,
                          std::size_t maxLen,
                          std::uint32_t timeoutMs) override {
        if (buffer == nullptr || maxLen == 0U) {
            return 0U;
        }
        if (rxQueue.empty()) {
            if (advanceClockOnEmptyRead && clock_ != nullptr && timeoutMs > 0U) {
                clock_->advanceMs(timeoutMs);
            }
            if (recorder_ != nullptr) {
                recorder_->record(HalCategory::Uart, "uart.readBytes", -1, 0, false);
            }
            return 0U;
        }

        const std::size_t toRead = std::min(maxLen, std::min(rxQueue.size(), maxBytesPerRead));
        for (std::size_t i = 0U; i < toRead; ++i) {
            buffer[i] = rxQueue.front();
            rxQueue.pop_front();
        }
        if (clock_ != nullptr && byteStepMs > 0U) {
            clock_->advanceMs(byteStepMs * static_cast<std::uint32_t>(toRead));
        }
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Uart, "uart.readBytes", -1,
                              static_cast<std::int64_t>(toRead), true);
        }
        return toRead;
    }

    std::size_t writeBytes(const std::uint8_t* data, std::size_t len) override {
        if (data == nullptr || len == 0U) {
            return 0U;
        }
        txHistory.insert(txHistory.end(), data, data + len);
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Uart, "uart.writeBytes", -1,
                              static_cast<std::int64_t>(len), true);
        }
        return len;
    }

private:
    EventRecorder* recorder_ = nullptr;
    MockClock* clock_ = nullptr;
};

class MockI2cBus : public water_core::II2cBus {
public:
    explicit MockI2cBus(EventRecorder* recorder = nullptr) : recorder_(recorder) {}

    bool begun = false;
    bool failBegin = false;
    bool failAll = false;
    std::int32_t failAfterOps = -1;
    std::int32_t opCount = 0;
    std::set<std::uint8_t> failReadRegs;
    std::set<std::uint8_t> failWriteRegs;
    std::map<std::pair<std::uint8_t, std::uint8_t>, std::vector<std::uint8_t>> regs;

    void setRegBytes(std::uint8_t addr7,
                     std::uint8_t reg,
                     const std::vector<std::uint8_t>& bytes) {
        regs[{addr7, reg}] = bytes;
    }

    void setReg16BE(std::uint8_t addr7, std::uint8_t reg, std::uint16_t val) {
        regs[{addr7, reg}] = {
            static_cast<std::uint8_t>((val >> 8U) & 0xFFU),
            static_cast<std::uint8_t>(val & 0xFFU)
        };
    }

    std::vector<std::uint8_t> getRegBytes(std::uint8_t addr7, std::uint8_t reg) const {
        const auto it = regs.find({addr7, reg});
        if (it == regs.end()) {
            return {};
        }
        return it->second;
    }

    bool begin(std::uint8_t sdaPin, std::uint8_t sclPin, std::uint32_t frequencyHz) override {
        (void)sdaPin;
        (void)sclPin;
        begun = !failBegin;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::I2c, "i2c.begin", -1,
                              static_cast<std::int64_t>(frequencyHz), begun);
        }
        return begun;
    }

    bool readRegister(std::uint8_t addr7,
                      std::uint8_t reg,
                      std::uint8_t* outBuf,
                      std::size_t len) override {
        if (outBuf == nullptr || len == 0U) {
            return false;
        }
        ++opCount;
        const bool limitHit = (failAfterOps >= 0 && opCount > failAfterOps);
        const bool regFail = (failReadRegs.count(reg) > 0U);
        const auto it = regs.find({addr7, reg});
        const bool ok = !failAll && !limitHit && !regFail &&
                        (it != regs.end()) && (it->second.size() >= len);
        if (ok) {
            for (std::size_t i = 0U; i < len; ++i) {
                outBuf[i] = it->second[i];
            }
        }
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::I2c, "i2c.readRegister", addr7, reg, ok);
        }
        return ok;
    }

    bool writeRegister(std::uint8_t addr7,
                       std::uint8_t reg,
                       const std::uint8_t* data,
                       std::size_t len) override {
        if (data == nullptr || len == 0U) {
            return false;
        }
        ++opCount;
        const bool limitHit = (failAfterOps >= 0 && opCount > failAfterOps);
        const bool regFail = (failWriteRegs.count(reg) > 0U);
        const bool ok = !failAll && !limitHit && !regFail;
        if (ok) {
            regs[{addr7, reg}] = std::vector<std::uint8_t>(data, data + len);
        }
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::I2c, "i2c.writeRegister", addr7, reg, ok);
        }
        return ok;
    }

private:
    EventRecorder* recorder_ = nullptr;
};

class MockNetworkClient : public water_core::INetworkClient {
public:
    explicit MockNetworkClient(EventRecorder* recorder = nullptr, MockClock* clock = nullptr)
        : recorder_(recorder), clock_(clock) {}

    bool shouldConnect = true;
    std::uint32_t connectLatencyMs = 200U;
    std::int32_t simulatedRssiDbm = -64;
    std::size_t connectCount = 0U;
    std::size_t disconnectCount = 0U;
    std::uint32_t lastConnectTimeoutMs = 0U;
    bool connectedState = false;

    bool connect(std::uint32_t timeoutMs, std::int32_t& outRssiDbm) override {
        ++connectCount;
        lastConnectTimeoutMs = timeoutMs;
        if (clock_ != nullptr && connectLatencyMs > 0U) {
            clock_->advanceMs(connectLatencyMs);
        }
        connectedState = shouldConnect;
        if (shouldConnect) {
            outRssiDbm = simulatedRssiDbm;
        }
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Network, "net.connect", -1,
                              static_cast<std::int64_t>(connectLatencyMs), shouldConnect);
        }
        return shouldConnect;
    }

    void disconnect() override {
        ++disconnectCount;
        connectedState = false;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Network, "net.disconnect", -1, 0);
        }
    }

    bool isConnected() const override {
        return connectedState;
    }

private:
    EventRecorder* recorder_ = nullptr;
    MockClock* clock_ = nullptr;
};

class MockPowerSleepController : public water_core::IPowerSleepController {
public:
    explicit MockPowerSleepController(EventRecorder* recorder = nullptr)
        : recorder_(recorder) {}

    bool sleepCalled = false;
    std::size_t sleepCount = 0U;
    std::uint64_t lastDurationUs = 0U;
    std::uint8_t simulatedResetReason = 5U;

    void enterDeepSleep(std::uint64_t durationUs) override {
        sleepCalled = true;
        ++sleepCount;
        lastDurationUs = durationUs;
        if (recorder_ != nullptr) {
            recorder_->record(HalCategory::Sleep, "sleep.enterDeepSleep", -1,
                              static_cast<std::int64_t>(durationUs));
        }
    }

    std::uint8_t getResetReason() const override {
        return simulatedResetReason;
    }

private:
    EventRecorder* recorder_ = nullptr;
};

struct MockHalBundle {
    MockClock clock{};
    EventRecorder recorder{&clock};
    MockGpioController gpio{&recorder};
    MockUartPort uart{&recorder, &clock};
    MockI2cBus i2c{&recorder};
    MockNetworkClient network{&recorder, &clock};
    MockPowerSleepController sleep{&recorder};
};

}  // namespace water_core_test

#endif  // WATER_CORE_MOCK_HAL_H
