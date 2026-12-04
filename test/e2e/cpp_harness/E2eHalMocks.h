#pragma once

#include <algorithm>
#include <cstdint>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "ContractAdapter.h"

namespace e2e_mocks {

struct E2eEvent {
    uint64_t seq = 0;
    uint32_t tMs = 0;
    std::string actor;
    std::string op;
    int64_t arg1 = 0;
    int64_t arg2 = 0;
    std::string detail;
};

struct EventLog {
    uint64_t nextSeq = 1;
    std::vector<E2eEvent> events;

    void record(uint32_t tMs, const std::string& actor, const std::string& op,
                int64_t arg1 = 0, int64_t arg2 = 0, const std::string& detail = "") {
        events.push_back(E2eEvent{nextSeq++, tMs, actor, op, arg1, arg2, detail});
    }
};

class E2eClock : public e2e_contract::IClock {
public:
    explicit E2eClock(EventLog& log) : log_(log) {}

    uint32_t millis() const override { return nowMs_; }

    void delayMs(uint32_t ms) override {
        log_.record(nowMs_, "clock", "delayMs", static_cast<int64_t>(ms), 0);
        nowMs_ += ms;
    }

    void advance(uint32_t ms) { nowMs_ += ms; }
    uint32_t now() const { return nowMs_; }

private:
    EventLog& log_;
    uint32_t nowMs_ = 0;
};

enum class PinModeState {
    UNSET = 0,
    OUTPUT = 1,
    INPUT_HIGH_Z = 2
};

struct PinState {
    PinModeState mode = PinModeState::UNSET;
    bool high = false;
    bool hold = false;
};

class E2eGpioController : public e2e_contract::IGpioController {
public:
    E2eGpioController(EventLog& log, E2eClock& clock) : log_(log), clock_(clock) {}

    void configureOutput(uint8_t pin, bool initialHigh) override {
        touchedPins_.insert(pin);
        auto& st = pins_[pin];
        st.mode = PinModeState::OUTPUT;
        st.high = initialHigh;
        log_.record(clock_.now(), "gpio", "configureOutput", pin, initialHigh ? 1 : 0);
    }

    void configureInputHighZ(uint8_t pin) override {
        touchedPins_.insert(pin);
        auto& st = pins_[pin];
        st.mode = PinModeState::INPUT_HIGH_Z;
        st.high = false;
        log_.record(clock_.now(), "gpio", "configureInputHighZ", pin, 0);
    }

    void write(uint8_t pin, bool high) override {
        touchedPins_.insert(pin);
        auto& st = pins_[pin];
        st.high = high;
        log_.record(clock_.now(), "gpio", "write", pin, high ? 1 : 0);
    }

    void setDeepSleepHold(uint8_t pin, bool enable) override {
        touchedPins_.insert(pin);
        pins_[pin].hold = enable;
        log_.record(clock_.now(), "gpio", "setDeepSleepHold", pin, enable ? 1 : 0);
    }

    void setGlobalDeepSleepHold(bool enable) override {
        globalHold_ = enable;
        log_.record(clock_.now(), "gpio", "setGlobalDeepSleepHold", enable ? 1 : 0, 0);
    }

    PinState stateOf(uint8_t pin) const {
        auto it = pins_.find(pin);
        if (it == pins_.end()) {
            return PinState{};
        }
        return it->second;
    }

    bool globalHold() const { return globalHold_; }
    const std::set<uint8_t>& touchedPins() const { return touchedPins_; }

private:
    EventLog& log_;
    E2eClock& clock_;
    std::map<uint8_t, PinState> pins_;
    std::set<uint8_t> touchedPins_;
    bool globalHold_ = false;
};

class E2eUartPort : public e2e_contract::IUartPort {
public:
    E2eUartPort(EventLog& log, E2eClock& clock) : log_(log), clock_(clock) {}

    void setStream(const std::vector<uint8_t>& bytes, uint32_t stallOnEmptyMs = 0) {
        rxBuffer_ = bytes;
        cursor_ = 0;
        stallOnEmptyMs_ = stallOnEmptyMs;
    }

    bool begin(uint32_t baud, uint8_t rxPin, uint8_t txPin) override {
        begun_ = true;
        ended_ = false;
        baudUsed_ = baud;
        rxPinUsed_ = rxPin;
        txPinUsed_ = txPin;
        log_.record(clock_.now(), "uart", "begin", static_cast<int64_t>(baud),
                    (static_cast<int64_t>(rxPin) << 8) | txPin);
        return true;
    }

    void end() override {
        ended_ = true;
        log_.record(clock_.now(), "uart", "end", 0, 0);
    }

    void flushInput() override {
        log_.record(clock_.now(), "uart", "flushInput", 0, 0);
    }

    size_t readBytes(uint8_t* buf, size_t maxLen, uint32_t timeoutMs) override {
        if (cursor_ >= rxBuffer_.size()) {
            const uint32_t adv = (stallOnEmptyMs_ > 0) ? std::min(stallOnEmptyMs_, timeoutMs) : timeoutMs;
            if (adv > 0) {
                clock_.advance(adv);
            }
            log_.record(clock_.now(), "uart", "readBytes", 0, static_cast<int64_t>(timeoutMs));
            return 0;
        }
        const size_t avail = rxBuffer_.size() - cursor_;
        const size_t n = std::min(maxLen, avail);
        for (size_t i = 0; i < n; ++i) {
            buf[i] = rxBuffer_[cursor_ + i];
        }
        cursor_ += n;
        log_.record(clock_.now(), "uart", "readBytes", static_cast<int64_t>(n), static_cast<int64_t>(timeoutMs));
        return n;
    }

    size_t writeBytes(const uint8_t* buf, size_t len) override {
        if (buf && len > 0) {
            txLog_.insert(txLog_.end(), buf, buf + len);
        }
        log_.record(clock_.now(), "uart", "writeBytes", static_cast<int64_t>(len), 0);
        return len;
    }

    bool isEnded() const { return ended_; }
    bool hasBegun() const { return begun_; }
    uint32_t baudUsed() const { return baudUsed_; }
    uint8_t rxPinUsed() const { return rxPinUsed_; }
    uint8_t txPinUsed() const { return txPinUsed_; }

private:
    EventLog& log_;
    E2eClock& clock_;
    std::vector<uint8_t> rxBuffer_;
    std::vector<uint8_t> txLog_;
    size_t cursor_ = 0;
    uint32_t stallOnEmptyMs_ = 0;
    bool begun_ = false;
    bool ended_ = false;
    uint32_t baudUsed_ = 0;
    uint8_t rxPinUsed_ = 0;
    uint8_t txPinUsed_ = 0;
};

class E2eI2cBus : public e2e_contract::II2cBus {
public:
    E2eI2cBus(EventLog& log, E2eClock& clock) : log_(log), clock_(clock) {}

    void setReg16(uint8_t addr7, uint8_t reg, uint16_t val) {
        regs_[{addr7, reg}] = val;
    }

    void injectReadNackAll(bool enable) { nackReadAll_ = enable; }
    void injectWriteNackAll(bool enable) { nackWriteAll_ = enable; }
    void injectReadNackReg(uint8_t reg) { nackReadRegs_.insert(reg); }
    void injectWriteNackReg(uint8_t reg) { nackWriteRegs_.insert(reg); }

    bool begin(uint8_t sdaPin, uint8_t sclPin, uint32_t frequencyHz) override {
        sdaPinUsed_ = sdaPin;
        sclPinUsed_ = sclPin;
        log_.record(clock_.now(), "i2c", "begin",
                    (static_cast<int64_t>(sdaPin) << 8) | sclPin,
                    static_cast<int64_t>(frequencyHz));
        return true;
    }

    bool readRegister(uint8_t addr7, uint8_t reg, uint8_t* outBuf, size_t len) override {
        lastAddrUsed_ = addr7;
        if (outBuf == nullptr || len == 0 || nackReadAll_ || nackReadRegs_.count(reg) > 0) {
            log_.record(clock_.now(), "i2c", "readRegister_NACK", addr7, reg);
            return false;
        }
        auto it = regs_.find({addr7, reg});
        uint16_t val = (it != regs_.end()) ? it->second : 0xFFFF;
        if (len >= 2) {
            outBuf[0] = static_cast<uint8_t>((val >> 8) & 0xFF);
            outBuf[1] = static_cast<uint8_t>(val & 0xFF);
            for (size_t i = 2; i < len; ++i) outBuf[i] = 0;
        } else {
            outBuf[0] = static_cast<uint8_t>((val >> 8) & 0xFF);
        }
        log_.record(clock_.now(), "i2c", "readRegister", addr7, reg);
        return true;
    }

    bool writeRegister(uint8_t addr7, uint8_t reg, const uint8_t* data, size_t len) override {
        lastAddrUsed_ = addr7;
        if (data == nullptr || len == 0 || nackWriteAll_ || nackWriteRegs_.count(reg) > 0) {
            log_.record(clock_.now(), "i2c", "writeRegister_NACK", addr7, reg);
            return false;
        }
        uint16_t val = 0;
        if (len >= 2) {
            val = static_cast<uint16_t>((static_cast<uint16_t>(data[0]) << 8) | data[1]);
        } else {
            val = static_cast<uint16_t>(data[0]);
        }
        regs_[{addr7, reg}] = val;
        writtenRegs_[reg] = val;
        log_.record(clock_.now(), "i2c", "writeRegister", addr7, reg);
        return true;
    }

    uint8_t lastAddrUsed() const { return lastAddrUsed_; }
    bool hasWritten(uint8_t reg) const { return writtenRegs_.count(reg) > 0; }
    uint16_t writtenVal(uint8_t reg) const {
        auto it = writtenRegs_.find(reg);
        return (it != writtenRegs_.end()) ? it->second : 0;
    }

private:
    EventLog& log_;
    E2eClock& clock_;
    std::map<std::pair<uint8_t, uint8_t>, uint16_t> regs_;
    std::map<uint8_t, uint16_t> writtenRegs_;
    std::set<uint8_t> nackReadRegs_;
    std::set<uint8_t> nackWriteRegs_;
    bool nackReadAll_ = false;
    bool nackWriteAll_ = false;
    uint8_t lastAddrUsed_ = 0;
    uint8_t sdaPinUsed_ = 0;
    uint8_t sclPinUsed_ = 0;
};

class E2eNetworkClient : public e2e_contract::INetworkClient {
public:
    E2eNetworkClient(EventLog& log, E2eClock& clock) : log_(log), clock_(clock) {}

    bool connectSuccess = true;
    uint32_t connectLatencyMs = 500;
    int32_t simulatedRssiDbm = -68;

    bool connect(uint32_t timeoutMs, int32_t& outRssiDbm) override {
        lastRequestedTimeoutMs_ = timeoutMs;
        const uint32_t elapsed = std::min(connectLatencyMs, timeoutMs);
        clock_.advance(elapsed);
        actualConnectMs_ += elapsed;
        if (connectSuccess && connectLatencyMs <= timeoutMs) {
            connected_ = true;
            outRssiDbm = simulatedRssiDbm;
            log_.record(clock_.now(), "net", "connect_ok", timeoutMs, elapsed);
            return true;
        }
        connected_ = false;
        outRssiDbm = 0;
        log_.record(clock_.now(), "net", "connect_fail", timeoutMs, elapsed);
        return false;
    }

    void disconnect() override {
        connected_ = false;
        disconnectCalls_++;
        log_.record(clock_.now(), "net", "disconnect", 0, 0);
    }

    bool isConnected() const override { return connected_; }
    uint32_t lastRequestedTimeoutMs() const { return lastRequestedTimeoutMs_; }
    uint32_t actualConnectMs() const { return actualConnectMs_; }
    int disconnectCalls() const { return disconnectCalls_; }

private:
    EventLog& log_;
    E2eClock& clock_;
    bool connected_ = false;
    uint32_t lastRequestedTimeoutMs_ = 0;
    uint32_t actualConnectMs_ = 0;
    int disconnectCalls_ = 0;
};

struct PreSleepSnapshot {
    bool enteredDeepSleep = false;
    uint64_t sleepDurationUs = 0;
    PinState gpio5{};
    PinState gpio0{};
    PinState gpio1{};
    bool globalHold = false;
    bool uartEnded = false;
    bool networkConnected = false;
};

class E2ePowerSleepController : public e2e_contract::IPowerSleepController {
public:
    E2ePowerSleepController(EventLog& log,
                            E2eClock& clock,
                            const E2eGpioController& gpio,
                            const E2eUartPort& uart,
                            const E2eNetworkClient& net,
                            uint8_t resetReason = 1)
        : log_(log), clock_(clock), gpio_(gpio), uart_(uart), net_(net), resetReason_(resetReason) {}

    void enterDeepSleep(uint64_t durationUs) override {
        snapshot_.enteredDeepSleep = true;
        snapshot_.sleepDurationUs = durationUs;
        snapshot_.gpio5 = gpio_.stateOf(5);
        snapshot_.gpio0 = gpio_.stateOf(0);
        snapshot_.gpio1 = gpio_.stateOf(1);
        snapshot_.globalHold = gpio_.globalHold();
        snapshot_.uartEnded = uart_.isEnded();
        snapshot_.networkConnected = net_.isConnected();
        log_.record(clock_.now(), "sleep", "enterDeepSleep", static_cast<int64_t>(durationUs), 0);
    }

    uint8_t getResetReason() const override { return resetReason_; }

    const PreSleepSnapshot& snapshot() const { return snapshot_; }

private:
    EventLog& log_;
    E2eClock& clock_;
    const E2eGpioController& gpio_;
    const E2eUartPort& uart_;
    const E2eNetworkClient& net_;
    uint8_t resetReason_ = 1;
    PreSleepSnapshot snapshot_{};
};

} // namespace e2e_mocks
