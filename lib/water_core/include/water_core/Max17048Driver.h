#ifndef WATER_CORE_MAX17048_DRIVER_H
#define WATER_CORE_MAX17048_DRIVER_H

#include <cstdint>
#include "water_core/HalInterfaces.h"

namespace water_core {

enum class Max17048Status : std::uint8_t {
    Ok = 0U,
    NullBus = 1U,
    I2cBusError = 2U,
    InvalidDeviceVersion = 3U,
    VoltageOutOfRange = 4U
};

struct Max17048Reading {
    float volts = 0.0f;
    float socPercent = 0.0f;    // Clamped to [0.0f, 100.0f]
    float rawSocPercent = 0.0f; // Unclamped raw register value (raw / 256.0f)
    std::uint16_t rawVcell = 0U;
    std::uint16_t rawSoc = 0U;
    std::uint16_t version = 0U;
    bool valid = false;
    Max17048Status status = Max17048Status::Ok;
};

class Max17048Driver {
public:
    static constexpr std::uint8_t kI2cAddress = 0x36U;
    static constexpr std::uint8_t kRegVcell = 0x02U;
    static constexpr std::uint8_t kRegSoc = 0x04U;
    static constexpr std::uint8_t kRegMode = 0x06U;
    static constexpr std::uint8_t kRegVersion = 0x08U;
    static constexpr std::uint8_t kRegConfig = 0x0CU;

    static constexpr float kVcellVoltsPerLsb = 78.125e-6f; // 78.125 uV / LSB
    static constexpr float kSocPctPerLsb = 1.0f / 256.0f;  // 1/256 % / LSB
    static constexpr float kMaxPlausibleVolts = 5.0f;      // MAX17048 abs max CELL = 5.0V
    static constexpr std::uint16_t kModeQuickStart = 0x4000U;
    static constexpr std::uint16_t kModeEnSleep = 0x2000U;
    static constexpr std::uint16_t kConfigAlertBit = 0x0020U;
    static constexpr std::uint16_t kConfigSleepBit = 0x0080U;
    static constexpr std::uint16_t kConfigAthdMask = 0x001FU;

    explicit Max17048Driver(II2cBus& bus, std::uint8_t address7 = kI2cAddress);

    // Reads VERSION (0x08) and rejects 0x0000 or 0xFFFF as InvalidDeviceVersion.
    Max17048Status probe(std::uint16_t& outVersion);

    // Probes VERSION (0x08), then reads VCELL (0x02) and SOC (0x04).
    Max17048Reading read();

    // Low-level big-endian 16-bit register helpers.
    Max17048Status readReg16(std::uint8_t reg, std::uint16_t& outValue);
    Max17048Status writeReg16(std::uint8_t reg, std::uint16_t value);

    // Configures CONFIG.ATHD (bits [4:0] = 32 - clampedPct, where clampedPct in [1..32]).
    Max17048Status setAlertThresholdPct(std::uint8_t thresholdPct);

    // Clears CONFIG.ALRT (bit 5) via read-modify-write.
    Max17048Status clearAlertFlag();

    // Triggers MODE.QuickStart (0x4000) or controls MODE.EnSleep + CONFIG.SLEEP.
    Max17048Status quickStart();
    Max17048Status setSleepEnabled(bool enableSleep);

private:
    II2cBus& bus_;
    std::uint8_t address7_;
};

}  // namespace water_core

#endif  // WATER_CORE_MAX17048_DRIVER_H
