#include "water_core/Max17048Driver.h"

#include <algorithm>

namespace water_core {

Max17048Driver::Max17048Driver(II2cBus& bus, std::uint8_t address7)
    : bus_(bus), address7_(address7) {}

Max17048Status Max17048Driver::readReg16(std::uint8_t reg, std::uint16_t& outValue) {
    std::uint8_t buf[2] = {0U, 0U};
    if (!bus_.readRegister(address7_, reg, buf, 2U)) {
        return Max17048Status::I2cBusError;
    }
    outValue = static_cast<std::uint16_t>(
        (static_cast<std::uint16_t>(buf[0]) << 8U) |
        static_cast<std::uint16_t>(buf[1]));
    return Max17048Status::Ok;
}

Max17048Status Max17048Driver::writeReg16(std::uint8_t reg, std::uint16_t value) {
    const std::uint8_t buf[2] = {
        static_cast<std::uint8_t>((value >> 8U) & 0xFFU),
        static_cast<std::uint8_t>(value & 0xFFU)
    };
    if (!bus_.writeRegister(address7_, reg, buf, 2U)) {
        return Max17048Status::I2cBusError;
    }
    return Max17048Status::Ok;
}

Max17048Status Max17048Driver::probe(std::uint16_t& outVersion) {
    std::uint16_t ver = 0U;
    const Max17048Status st = readReg16(kRegVersion, ver);
    if (st != Max17048Status::Ok) {
        return st;
    }
    if (ver == 0x0000U || ver == 0xFFFFU) {
        outVersion = ver;
        return Max17048Status::InvalidDeviceVersion;
    }
    outVersion = ver;
    return Max17048Status::Ok;
}

Max17048Reading Max17048Driver::read() {
    Max17048Reading reading{};

    const Max17048Status probeSt = probe(reading.version);
    if (probeSt != Max17048Status::Ok) {
        reading.status = probeSt;
        reading.valid = false;
        return reading;
    }

    const Max17048Status vcellSt = readReg16(kRegVcell, reading.rawVcell);
    if (vcellSt != Max17048Status::Ok) {
        reading.status = vcellSt;
        reading.valid = false;
        return reading;
    }

    const Max17048Status socSt = readReg16(kRegSoc, reading.rawSoc);
    if (socSt != Max17048Status::Ok) {
        reading.status = socSt;
        reading.valid = false;
        return reading;
    }

    reading.volts = static_cast<float>(reading.rawVcell) * kVcellVoltsPerLsb;
    reading.rawSocPercent = static_cast<float>(reading.rawSoc) * kSocPctPerLsb;
    reading.socPercent = std::clamp(reading.rawSocPercent, 0.0f, 100.0f);

    if (reading.rawVcell == 0U || reading.volts > kMaxPlausibleVolts) {
        reading.status = Max17048Status::VoltageOutOfRange;
        reading.valid = false;
        return reading;
    }

    reading.status = Max17048Status::Ok;
    reading.valid = true;
    return reading;
}

Max17048Status Max17048Driver::setAlertThresholdPct(std::uint8_t thresholdPct) {
    const std::uint8_t clamped = std::clamp<std::uint8_t>(thresholdPct, 1U, 32U);
    const std::uint16_t athd = static_cast<std::uint16_t>(32U - clamped);

    std::uint16_t cfg = 0U;
    const Max17048Status rdSt = readReg16(kRegConfig, cfg);
    if (rdSt != Max17048Status::Ok) {
        return rdSt;
    }

    const std::uint16_t newCfg = static_cast<std::uint16_t>(
        (cfg & static_cast<std::uint16_t>(~kConfigAthdMask)) |
        (athd & kConfigAthdMask));
    return writeReg16(kRegConfig, newCfg);
}

Max17048Status Max17048Driver::clearAlertFlag() {
    std::uint16_t cfg = 0U;
    const Max17048Status rdSt = readReg16(kRegConfig, cfg);
    if (rdSt != Max17048Status::Ok) {
        return rdSt;
    }

    const std::uint16_t newCfg = static_cast<std::uint16_t>(
        cfg & static_cast<std::uint16_t>(~kConfigAlertBit));
    return writeReg16(kRegConfig, newCfg);
}

Max17048Status Max17048Driver::quickStart() {
    std::uint16_t mode = 0U;
    const Max17048Status rdSt = readReg16(kRegMode, mode);
    if (rdSt != Max17048Status::Ok) {
        return rdSt;
    }

    const std::uint16_t newMode = static_cast<std::uint16_t>(mode | kModeQuickStart);
    return writeReg16(kRegMode, newMode);
}

Max17048Status Max17048Driver::setSleepEnabled(bool enableSleep) {
    std::uint16_t mode = 0U;
    const Max17048Status modeRdSt = readReg16(kRegMode, mode);
    if (modeRdSt != Max17048Status::Ok) {
        return modeRdSt;
    }

    if (enableSleep) {
        const std::uint16_t newMode = static_cast<std::uint16_t>(mode | kModeEnSleep);
        const Max17048Status modeWrSt = writeReg16(kRegMode, newMode);
        if (modeWrSt != Max17048Status::Ok) {
            return modeWrSt;
        }
    }

    std::uint16_t cfg = 0U;
    const Max17048Status cfgRdSt = readReg16(kRegConfig, cfg);
    if (cfgRdSt != Max17048Status::Ok) {
        return cfgRdSt;
    }

    const std::uint16_t newCfg = enableSleep
        ? static_cast<std::uint16_t>(cfg | kConfigSleepBit)
        : static_cast<std::uint16_t>(cfg & static_cast<std::uint16_t>(~kConfigSleepBit));
    const Max17048Status cfgWrSt = writeReg16(kRegConfig, newCfg);
    if (cfgWrSt != Max17048Status::Ok) {
        return cfgWrSt;
    }

    if (!enableSleep) {
        const std::uint16_t newMode = static_cast<std::uint16_t>(
            mode & static_cast<std::uint16_t>(~kModeEnSleep));
        return writeReg16(kRegMode, newMode);
    }

    return Max17048Status::Ok;
}

}  // namespace water_core
