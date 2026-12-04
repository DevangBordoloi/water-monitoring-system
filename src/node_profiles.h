#ifndef WATER_MONITOR_NODE_PROFILES_H
#define WATER_MONITOR_NODE_PROFILES_H

// Pure C++17 compile-time and runtime profiles for Roof and Courtyard solar tank nodes.
// Intentionally free of Arduino/ESP32 headers so host E2E & native tests can include directly.

#include "water_core/Config.h"

namespace node_profiles {

inline water_core::NodeConfig makeRoofProfile() {
    water_core::NodeConfig cfg = water_core::makeDefaultRoofConfig();
    cfg.nodeId = water_core::NodeId::Roof;

    // Canonical schematic & PCB GPIO assignment (ESP32-C3 SuperMini U1)
    cfg.pins.uartTxPin = 0U;          // GPIO0 (U1.9)  -> U3.3 RX
    cfg.pins.uartRxPin = 1U;          // GPIO1 (U1.10) <- U3.2 TX
    cfg.pins.sensorPowerEnPin = 5U;   // GPIO5 (U1.1)  -> R1 (100R) -> Q1.G (AO3401A)
    cfg.pins.sensorPowerActiveLow = true;
    cfg.pins.i2cSdaPin = 6U;          // GPIO6 (U1.2)  -> U6.8 SDA + R3 (4.7k to 3V3)
    cfg.pins.i2cSclPin = 7U;          // GPIO7 (U1.3)  -> U6.7 SCL + R4 (4.7k to 3V3)
    cfg.pins.i2cClockHz = 100000U;

    // Overhead Roof Tank default geometry (Vertical Cylinder, 110cm dia x 120cm max depth ~ 1140 L)
    cfg.tank.shape = water_core::TankShape::CylinderVertical;
    cfg.tank.mountMode = water_core::SensorMountMode::SubmersibleBottom;
    cfg.tank.diameterCm = 110.0f;
    cfg.tank.maxDepthCm = 120.0f;
    cfg.tank.mountHeightCm = 0.0f;

    // Alert thresholds & bounded fail-safe budgets
    cfg.alerts.lowWaterPct = 20.0f;
    cfg.alerts.tankFullPct = 95.0f;
    cfg.alerts.lowBatteryPct = 20.0f;
    cfg.alerts.lowBatteryVolts = 3.45f;

    cfg.wifiConnectTimeoutMs = 10000U;
    cfg.publishTimeoutMs = 8000U;
    cfg.normalSleepSeconds = 600U;       // 10 min normal interval
    cfg.lowBatterySleepSeconds = 1800U;  // 30 min power-save interval
    cfg.lowBatterySleepThresholdPct = 25.0f;
    cfg.max17048AlertThresholdPct = 20U;
    return cfg;
}

inline water_core::NodeConfig makeCourtyardProfile() {
    water_core::NodeConfig cfg = water_core::makeDefaultCourtyardConfig();
    cfg.nodeId = water_core::NodeId::Courtyard;

    // Canonical schematic & PCB GPIO assignment (ESP32-C3 SuperMini U1)
    cfg.pins.uartTxPin = 0U;          // GPIO0 (U1.9)  -> U3.3 RX
    cfg.pins.uartRxPin = 1U;          // GPIO1 (U1.10) <- U3.2 TX
    cfg.pins.sensorPowerEnPin = 5U;   // GPIO5 (U1.1)  -> R1 (100R) -> Q1.G (AO3401A)
    cfg.pins.sensorPowerActiveLow = true;
    cfg.pins.i2cSdaPin = 6U;          // GPIO6 (U1.2)  -> U6.8 SDA + R3 (4.7k to 3V3)
    cfg.pins.i2cSclPin = 7U;          // GPIO7 (U1.3)  -> U6.7 SCL + R4 (4.7k to 3V3)
    cfg.pins.i2cClockHz = 100000U;

    // Courtyard Ground Sump Tank default geometry (Rectangular, 150cm L x 100cm W x 100cm max depth = 1500 L)
    cfg.tank.shape = water_core::TankShape::Rectangular;
    cfg.tank.mountMode = water_core::SensorMountMode::SubmersibleBottom;
    cfg.tank.lengthCm = 150.0f;
    cfg.tank.widthCm = 100.0f;
    cfg.tank.maxDepthCm = 100.0f;
    cfg.tank.mountHeightCm = 0.0f;

    // Alert thresholds & bounded fail-safe budgets
    cfg.alerts.lowWaterPct = 20.0f;
    cfg.alerts.tankFullPct = 95.0f;
    cfg.alerts.lowBatteryPct = 20.0f;
    cfg.alerts.lowBatteryVolts = 3.45f;

    cfg.wifiConnectTimeoutMs = 10000U;
    cfg.publishTimeoutMs = 8000U;
    cfg.normalSleepSeconds = 600U;       // 10 min normal interval
    cfg.lowBatterySleepSeconds = 1800U;  // 30 min power-save interval
    cfg.lowBatterySleepThresholdPct = 25.0f;
    cfg.max17048AlertThresholdPct = 20U;
    return cfg;
}

inline water_core::NodeConfig makeActiveNodeProfile() {
#if defined(NODE_COURTYARD)
    return makeCourtyardProfile();
#else
    return makeRoofProfile();
#endif
}

}  // namespace node_profiles

#endif  // WATER_MONITOR_NODE_PROFILES_H
