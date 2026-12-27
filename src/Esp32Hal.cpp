#include "Esp32Hal.h"

namespace esp32_hal {

// ---------------------------------------------------------------------------
// Esp32GpioController
// ---------------------------------------------------------------------------

void Esp32GpioController::configureOutput(std::uint8_t pin, bool initialHigh) {
    // Pre-load output latch level BEFORE enabling push-pull output mode to prevent
    // transient LOW glitches on active-LOW P-MOSFET gate Q1 (GPIO5).
    digitalWrite(pin, initialHigh ? HIGH : LOW);
    pinMode(pin, OUTPUT);
    digitalWrite(pin, initialHigh ? HIGH : LOW);
}

void Esp32GpioController::configureInputHighZ(std::uint8_t pin) {
    // Place UART pins (GPIO0 / GPIO1) into floating high-Z input (no pull-up/down)
    // before cutting U3 high-side VCC via Q1, preventing ESD-diode back-powering.
    pinMode(pin, INPUT);
    gpio_pullup_dis(static_cast<gpio_num_t>(pin));
    gpio_pulldown_dis(static_cast<gpio_num_t>(pin));
}

void Esp32GpioController::write(std::uint8_t pin, bool high) {
    digitalWrite(pin, high ? HIGH : LOW);
}

void Esp32GpioController::setDeepSleepHold(std::uint8_t pin, bool enable) {
    const gpio_num_t gpioNum = static_cast<gpio_num_t>(pin);
    if (enable) {
        gpio_hold_en(gpioNum);
    } else {
        gpio_hold_dis(gpioNum);
    }
}

void Esp32GpioController::setGlobalDeepSleepHold(bool enable) {
    if (enable) {
        gpio_deep_sleep_hold_en();
    } else {
        gpio_deep_sleep_hold_dis();
    }
}

// ---------------------------------------------------------------------------
// Esp32UartPort (UART1 on GPIO1 RX / GPIO0 TX)
// ---------------------------------------------------------------------------

Esp32UartPort::Esp32UartPort(HardwareSerial& serial) : serial_(serial) {}

bool Esp32UartPort::begin(std::uint32_t baudRate, std::uint8_t rxPin, std::uint8_t txPin) {
    serial_.begin(baudRate, SERIAL_8N1, static_cast<int8_t>(rxPin), static_cast<int8_t>(txPin));
    active_ = true;
    return true;
}

void Esp32UartPort::end() {
    if (active_) {
        serial_.end();
        active_ = false;
    }
}

void Esp32UartPort::flushInput() {
    while (serial_.available() > 0) {
        (void)serial_.read();
    }
}

std::size_t Esp32UartPort::readBytes(std::uint8_t* buffer, std::size_t maxLen, std::uint32_t timeoutMs) {
    if (buffer == nullptr || maxLen == 0U) {
        return 0U;
    }
    const std::uint32_t startMs = ::millis();
    std::size_t count = 0U;
    while (count < maxLen) {
        while (serial_.available() > 0 && count < maxLen) {
            const int ch = serial_.read();
            if (ch < 0) {
                break;
            }
            buffer[count++] = static_cast<std::uint8_t>(ch);
        }
        if (count >= maxLen) {
            break;
        }
        const std::uint32_t elapsedMs = ::millis() - startMs;
        if (elapsedMs >= timeoutMs) {
            break;
        }
        ::delay(1);
    }
    return count;
}

std::size_t Esp32UartPort::writeBytes(const std::uint8_t* data, std::size_t len) {
    if (data == nullptr || len == 0U || !active_) {
        return 0U;
    }
    return serial_.write(data, len);
}

// ---------------------------------------------------------------------------
// Esp32I2cBus (TwoWire on GPIO6 SDA / GPIO7 SCL, MAX17048 @ 0x36)
// ---------------------------------------------------------------------------

Esp32I2cBus::Esp32I2cBus(TwoWire& wire) : wire_(wire) {}

bool Esp32I2cBus::begin(std::uint8_t sdaPin, std::uint8_t sclPin, std::uint32_t frequencyHz) {
    if (!wire_.begin(static_cast<int>(sdaPin), static_cast<int>(sclPin), frequencyHz)) {
        return false;
    }
    initialized_ = true;
    return true;
}

bool Esp32I2cBus::readRegister(std::uint8_t addr7,
                               std::uint8_t reg,
                               std::uint8_t* outBuf,
                               std::size_t len) {
    if (!initialized_ || outBuf == nullptr || len == 0U) {
        return false;
    }
    wire_.beginTransmission(addr7);
    wire_.write(reg);
    // Repeated start (false) for register read on MAX17048 (0x36)
    if (wire_.endTransmission(false) != 0U) {
        return false;
    }
    const std::size_t received = wire_.requestFrom(addr7, static_cast<std::uint8_t>(len));
    if (received != len) {
        while (wire_.available() > 0) {
            (void)wire_.read();
        }
        return false;
    }
    for (std::size_t i = 0U; i < len; ++i) {
        if (wire_.available() <= 0) {
            return false;
        }
        outBuf[i] = static_cast<std::uint8_t>(wire_.read());
    }
    return true;
}

bool Esp32I2cBus::writeRegister(std::uint8_t addr7,
                                std::uint8_t reg,
                                const std::uint8_t* data,
                                std::size_t len) {
    if (!initialized_ || (len > 0U && data == nullptr)) {
        return false;
    }
    wire_.beginTransmission(addr7);
    wire_.write(reg);
    for (std::size_t i = 0U; i < len; ++i) {
        wire_.write(data[i]);
    }
    return (wire_.endTransmission(true) == 0U);
}

// ---------------------------------------------------------------------------
// Esp32Clock
// ---------------------------------------------------------------------------

std::uint32_t Esp32Clock::millis() const {
    return ::millis();
}

void Esp32Clock::delayMs(std::uint32_t ms) {
    ::delay(ms);
}

// ---------------------------------------------------------------------------
// Esp32NetworkClient (Direct 2.4 GHz Home Wi-Fi with Bounded Timeout)
// ---------------------------------------------------------------------------

Esp32NetworkClient::Esp32NetworkClient(const char* ssid, const char* password)
    : ssid_(ssid), password_(password) {}

bool Esp32NetworkClient::connect(std::uint32_t timeoutMs, std::int32_t& outRssiDbm) {
    outRssiDbm = 0;
    if (ssid_ == nullptr || ssid_[0] == '\0' || timeoutMs == 0U) {
        return false;
    }

    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    // Limit TX power slightly on ESP32-C3 SuperMini to avoid LDO sag and ceramic antenna detuning
    esp_wifi_set_max_tx_power(52);  // 13.0 dBm (units of 0.25 dBm)
    WiFi.begin(ssid_, password_);

    const std::uint32_t startMs = ::millis();
    while (WiFi.status() != WL_CONNECTED) {
        const std::uint32_t elapsedMs = ::millis() - startMs;
        if (elapsedMs >= timeoutMs) {
            WiFi.disconnect(true, false);
            WiFi.mode(WIFI_OFF);
            return false;
        }
        ::delay(25);
    }

    outRssiDbm = static_cast<std::int32_t>(WiFi.RSSI());
    return true;
}

void Esp32NetworkClient::disconnect() {
    WiFi.disconnect(true, false);
    WiFi.mode(WIFI_OFF);
}

bool Esp32NetworkClient::isConnected() const {
    return (WiFi.status() == WL_CONNECTED);
}

// ---------------------------------------------------------------------------
// Esp32PowerSleepController
// ---------------------------------------------------------------------------

void Esp32PowerSleepController::enterDeepSleep(std::uint64_t durationUs) {
#ifdef DEBUG_BENCH
    // Bench: skip deep sleep so USB serial stays up; release holds so the next cycle can drive GPIO5.
    Serial.printf("[bench] would deep-sleep %llus; waiting 10s instead\n",
                  static_cast<unsigned long long>(durationUs / 1000000ULL));
    Serial.flush();
    delay(10000);
    gpio_deep_sleep_hold_dis();
    return;
#endif
#if defined(WOKWI_SIM)
    Serial.printf("[WOKWI] Entering deep sleep for %llu s...\r\n",
                  static_cast<unsigned long long>(durationUs / 1000000ULL));
    Serial.flush();
#endif
    esp_sleep_enable_timer_wakeup(durationUs);
    esp_deep_sleep_start();
}

std::uint8_t Esp32PowerSleepController::getResetReason() const {
    return static_cast<std::uint8_t>(esp_reset_reason());
}

}  // namespace esp32_hal
