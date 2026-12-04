#ifndef WATER_MONITOR_ESP32_HAL_H
#define WATER_MONITOR_ESP32_HAL_H

#include <cstddef>
#include <cstdint>

#include <Arduino.h>
#include <HardwareSerial.h>
#include <WiFi.h>
#include <Wire.h>
#include <driver/gpio.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <esp_wifi.h>

#include "water_core/HalInterfaces.h"

namespace esp32_hal {

// Canonical schematic & PCB GPIO assignment on ESP32-C3 SuperMini (U1)
static constexpr gpio_num_t kCanonicalUartTxGpio    = GPIO_NUM_0;  // U1.9  -> U3.3 RX
static constexpr gpio_num_t kCanonicalUartRxGpio    = GPIO_NUM_1;  // U1.10 <- U3.2 TX
static constexpr gpio_num_t kCanonicalSensorPwrGpio = GPIO_NUM_5;  // U1.1  -> R1 -> Q1.G
static constexpr gpio_num_t kCanonicalI2cSdaGpio    = GPIO_NUM_6;  // U1.2  -> U6.8 SDA
static constexpr gpio_num_t kCanonicalI2cSclGpio    = GPIO_NUM_7;  // U1.3  -> U6.7 SCL
static constexpr std::uint8_t kCanonicalMax17048Addr = 0x36;       // U6 MAX17048G+T10 7-bit I2C address

class Esp32GpioController final : public water_core::IGpioController {
public:
    Esp32GpioController() = default;
    ~Esp32GpioController() override = default;

    void configureOutput(std::uint8_t pin, bool initialHigh) override;
    void configureInputHighZ(std::uint8_t pin) override;
    void write(std::uint8_t pin, bool high) override;
    void setDeepSleepHold(std::uint8_t pin, bool enable) override;
    void setGlobalDeepSleepHold(bool enable) override;
};

class Esp32UartPort final : public water_core::IUartPort {
public:
    explicit Esp32UartPort(HardwareSerial& serial = Serial1);
    ~Esp32UartPort() override = default;

    bool begin(std::uint32_t baudRate, std::uint8_t rxPin, std::uint8_t txPin) override;
    void end() override;
    void flushInput() override;
    std::size_t readBytes(std::uint8_t* buffer, std::size_t maxLen, std::uint32_t timeoutMs) override;
    std::size_t writeBytes(const std::uint8_t* data, std::size_t len) override;

private:
    HardwareSerial& serial_;
    bool active_ = false;
};

class Esp32I2cBus final : public water_core::II2cBus {
public:
    explicit Esp32I2cBus(TwoWire& wire = Wire);
    ~Esp32I2cBus() override = default;

    bool begin(std::uint8_t sdaPin, std::uint8_t sclPin, std::uint32_t frequencyHz) override;
    bool readRegister(std::uint8_t addr7,
                      std::uint8_t reg,
                      std::uint8_t* outBuf,
                      std::size_t len) override;
    bool writeRegister(std::uint8_t addr7,
                       std::uint8_t reg,
                       const std::uint8_t* data,
                       std::size_t len) override;

private:
    TwoWire& wire_;
    bool initialized_ = false;
};

class Esp32Clock final : public water_core::IClock {
public:
    Esp32Clock() = default;
    ~Esp32Clock() override = default;

    std::uint32_t millis() const override;
    void delayMs(std::uint32_t ms) override;
};

class Esp32NetworkClient final : public water_core::INetworkClient {
public:
    Esp32NetworkClient(const char* ssid, const char* password);
    ~Esp32NetworkClient() override = default;

    bool connect(std::uint32_t timeoutMs, std::int32_t& outRssiDbm) override;
    void disconnect() override;
    bool isConnected() const override;

private:
    const char* ssid_;
    const char* password_;
};

class Esp32PowerSleepController final : public water_core::IPowerSleepController {
public:
    Esp32PowerSleepController() = default;
    ~Esp32PowerSleepController() override = default;

    void enterDeepSleep(std::uint64_t durationUs) override;
    std::uint8_t getResetReason() const override;
};

}  // namespace esp32_hal

#endif  // WATER_MONITOR_ESP32_HAL_H
