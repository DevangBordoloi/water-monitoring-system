#ifndef WATER_CORE_HAL_INTERFACES_H
#define WATER_CORE_HAL_INTERFACES_H

#include <cstddef>
#include <cstdint>

namespace water_core {

class IGpioController {
public:
    virtual ~IGpioController() = default;
    IGpioController(const IGpioController&) = delete;
    IGpioController& operator=(const IGpioController&) = delete;

    // Configures pin as push-pull output, pre-loading initialHigh BEFORE enabling output driver
    // to prevent power-switch glitches on active-LOW MOSFET gates (GPIO5).
    virtual void configureOutput(std::uint8_t pin, bool initialHigh) = 0;

    // Configures pin as floating high-impedance input (no pull-up/pull-down).
    // Used on UART RX/TX pins before powering off U3 to prevent ESD-diode back-powering.
    virtual void configureInputHighZ(std::uint8_t pin) = 0;

    virtual void write(std::uint8_t pin, bool high) = 0;

    // Enables or disables per-pin pad hold across deep sleep (e.g., GPIO5).
    virtual void setDeepSleepHold(std::uint8_t pin, bool enable) = 0;

    // Enables or disables global deep-sleep GPIO pad hold.
    virtual void setGlobalDeepSleepHold(bool enable) = 0;

protected:
    IGpioController() = default;
};

class IUartPort {
public:
    virtual ~IUartPort() = default;
    IUartPort(const IUartPort&) = delete;
    IUartPort& operator=(const IUartPort&) = delete;

    virtual bool begin(std::uint32_t baudRate, std::uint8_t rxPin, std::uint8_t txPin) = 0;
    virtual void end() = 0;
    virtual void flushInput() = 0;

    // Attempts to read up to maxLen bytes. Returns number of bytes actually read [0..maxLen].
    // When maxLen == 1, waits up to timeoutMs for a single byte.
    virtual std::size_t readBytes(std::uint8_t* buffer, std::size_t maxLen, std::uint32_t timeoutMs) = 0;

    // Writes up to len bytes (used for polled/command-triggered UART sensors). Returns bytes written.
    virtual std::size_t writeBytes(const std::uint8_t* data, std::size_t len) = 0;

protected:
    IUartPort() = default;
};

class II2cBus {
public:
    virtual ~II2cBus() = default;
    II2cBus(const II2cBus&) = delete;
    II2cBus& operator=(const II2cBus&) = delete;

    virtual bool begin(std::uint8_t sdaPin, std::uint8_t sclPin, std::uint32_t frequencyHz) = 0;

    // Writes 1-byte register pointer with repeated-START (or STOP+START), then reads len bytes.
    // Returns false on NACK, bus error, or short read (e.g., outBuf == nullptr or len == 0).
    virtual bool readRegister(std::uint8_t addr7,
                              std::uint8_t reg,
                              std::uint8_t* outBuf,
                              std::size_t len) = 0;

    // Writes 1-byte register pointer followed by len bytes in a single I2C transaction.
    // Returns false on NACK or bus error.
    virtual bool writeRegister(std::uint8_t addr7,
                               std::uint8_t reg,
                               const std::uint8_t* data,
                               std::size_t len) = 0;

protected:
    II2cBus() = default;
};

class IClock {
public:
    virtual ~IClock() = default;
    IClock(const IClock&) = delete;
    IClock& operator=(const IClock&) = delete;

    virtual std::uint32_t millis() const = 0;
    virtual void delayMs(std::uint32_t ms) = 0;

protected:
    IClock() = default;
};

class INetworkClient {
public:
    virtual ~INetworkClient() = default;
    INetworkClient(const INetworkClient&) = delete;
    INetworkClient& operator=(const INetworkClient&) = delete;

    // Bounded-timeout network association. On success returns true and writes outRssiDbm.
    // On timeout/failure returns false and leaves radio ready for disconnect().
    virtual bool connect(std::uint32_t timeoutMs, std::int32_t& outRssiDbm) = 0;
    virtual void disconnect() = 0;
    virtual bool isConnected() const = 0;

protected:
    INetworkClient() = default;
};

class IPowerSleepController {
public:
    virtual ~IPowerSleepController() = default;
    IPowerSleepController(const IPowerSleepController&) = delete;
    IPowerSleepController& operator=(const IPowerSleepController&) = delete;

    virtual void enterDeepSleep(std::uint64_t durationUs) = 0;
    virtual std::uint8_t getResetReason() const = 0;

protected:
    IPowerSleepController() = default;
};

}  // namespace water_core

#endif  // WATER_CORE_HAL_INTERFACES_H
