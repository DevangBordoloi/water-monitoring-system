#ifndef WATER_CORE_CONFIG_H
#define WATER_CORE_CONFIG_H

#include <array>
#include <cstddef>
#include <cstdint>

namespace water_core {

enum class NodeId : std::uint8_t {
    Roof = 0U,
    Courtyard = 1U
};

enum class ChecksumMode : std::uint8_t {
    Sum8 = 0U,
    Xor = 1U,
    None = 2U
};

enum class Endianness : std::uint8_t {
    BigEndian = 0U,
    LittleEndian = 1U
};

enum class TankShape : std::uint8_t {
    CylinderVertical = 0U,
    Rectangular = 1U,
    CylinderHorizontal = 2U
};

enum class SensorMountMode : std::uint8_t {
    SubmersibleBottom = 0U,
    TopDownDistance = 1U
};

struct PinConfig {
    std::uint8_t uartTxPin = 0U;        // GPIO0 (U1.9)  -> U3.3 RX
    std::uint8_t uartRxPin = 1U;        // GPIO1 (U1.10) <- U3.2 TX
    std::uint8_t sensorPowerEnPin = 5U; // GPIO5 (U1.1)  -> R1 -> Q1.G
    bool sensorPowerActiveLow = true;   // Active-LOW P-MOSFET (AO3401A)
    std::uint8_t i2cSdaPin = 6U;        // GPIO6 (U1.2)  -> U6.8 SDA
    std::uint8_t i2cSclPin = 7U;        // GPIO7 (U1.3)  -> U6.7 SCL
    std::uint32_t i2cClockHz = 100000U; // 100 kHz standard mode
};

struct UartProtocolConfig {
    std::uint32_t baudRate = 9600U;

    // Frame sync header: 0, 1, or 2 bytes (default 1 byte: 0xFF)
    std::uint8_t headerByte0 = 0xFFU;
    std::uint8_t headerByte1 = 0x00U;
    std::uint8_t headerLength = 1U;     // Valid range: 0..2

    // Total binary frame length including header and optional trailing checksum byte
    std::size_t frameLength = 4U;       // Default: [0xFF, DATA_H, DATA_L, SUM8]

    ChecksumMode checksumMode = ChecksumMode::Sum8;
    std::size_t checksumIndex = 3U;     // Byte index of checksum inside frame
    bool checksumIncludesHeader = true; // True for standard 0xFF + H + L == SUM8

    // Payload extraction
    std::size_t payloadOffset = 1U;     // Byte index of raw depth/distance integer
    std::size_t payloadLength = 2U;     // Valid range: 1, 2, or 4 bytes
    Endianness payloadEndianness = Endianness::BigEndian;

    // Raw integer -> millimeters conversion: mm = raw * rawToMmScale + rawOffsetMm
    // Distance in cm = mm * 0.1f
    float rawToMmScale = 1.0f;
    float rawOffsetMm = 0.0f;

    // Optional trigger/poll command sent before reading (pollCommandLength == 0 -> streaming)
    std::array<std::uint8_t, 8> pollCommand = {{0U, 0U, 0U, 0U, 0U, 0U, 0U, 0U}};
    std::size_t pollCommandLength = 0U;

    // Timing & filtering
    std::uint32_t warmUpMs = 400U;               // Sensor rail stabilization after Q1 ON
    bool flushAfterWarmUp = false;               // Optional flush after warm-up delay
    bool flushBeforeSampling = false;            // Optional flush at start of readReading()
    std::uint32_t byteTimeoutMs = 100U;          // Max wait per incoming byte
    std::uint32_t frameTimeoutMs = 500U;         // Max wait for one complete frame
    std::uint32_t totalAcquisitionTimeoutMs = 3000U; // Hard cap across all attempts
    std::size_t sampleCount = 5U;                // Target valid samples for median filter
    std::size_t minValidSamples = 3U;            // Minimum retained samples required
    std::size_t maxSampleAttempts = 10U;         // Upper bound on frame acquisition attempts
    float outlierThresholdCm = 15.0f;            // Max allowed deviation from median (<=0 disables)
    float minValidDistanceCm = 0.0f;             // Minimum valid sensor reading in cm
    float maxValidDistanceCm = 500.0f;           // Maximum valid sensor reading in cm
};

struct TankGeometry {
    TankShape shape = TankShape::CylinderVertical;
    SensorMountMode mountMode = SensorMountMode::SubmersibleBottom;

    // Dimensions in centimeters
    float diameterCm = 110.0f;          // CylinderVertical & CylinderHorizontal
    float widthCm = 100.0f;             // Rectangular
    float lengthCm = 150.0f;            // Rectangular & CylinderHorizontal

    // Height / depth bounds in centimeters and linear calibration adjustments
    float maxDepthCm = 120.0f;          // 100% fill reference depth
    float mountHeightCm = 0.0f;         // TopDown: sensor height above floor; Submersible: probe offset above floor
    float deadZoneCm = 0.0f;            // Sensor minimum blind zone
    float zeroOffsetMm = 0.0f;          // Linear zero offset in mm
    float scaleFactor = 1.0f;           // Linear scale factor
};

struct AlertThresholds {
    float lowWaterPct = 20.0f;
    float tankFullPct = 95.0f;
    float lowBatteryPct = 20.0f;
    float lowBatteryVolts = 3.45f;

    float hysteresisPct = 2.0f;
    float hysteresisVolts = 0.05f;

    bool enableLowWaterAlert = true;
    bool enableTankFullAlert = true;
    bool enableLowBatterySocAlert = true;
    bool enableLowBatteryVoltAlert = true;
    bool enableSensorFaultAlert = true;
};

struct NodeConfig {
    NodeId nodeId = NodeId::Roof;
    PinConfig pins{};
    UartProtocolConfig uart{};
    TankGeometry tank{};
    AlertThresholds alerts{};

    // Bounded network/telemetry budgets (battery fail-safe)
    std::uint32_t wifiConnectTimeoutMs = 10000U;
    std::uint32_t publishTimeoutMs = 8000U;

    // Adaptive deep-sleep intervals (seconds)
    std::uint32_t normalSleepSeconds = 600U;      // 10 minutes
    std::uint32_t lowBatterySleepSeconds = 1800U; // 30 minutes
    float lowBatterySleepThresholdPct = 25.0f;
    std::uint32_t faultSleepSeconds = 600U;

    // MAX17048 hardware alert threshold [1..32]%
    std::uint8_t max17048AlertThresholdPct = 20U;
};

inline NodeConfig makeDefaultRoofConfig() {
    NodeConfig cfg{};
    cfg.nodeId = NodeId::Roof;
    cfg.tank.shape = TankShape::CylinderVertical;
    cfg.tank.mountMode = SensorMountMode::SubmersibleBottom;
    cfg.tank.diameterCm = 110.0f;
    cfg.tank.maxDepthCm = 120.0f;
    cfg.tank.mountHeightCm = 0.0f;
    return cfg;
}

inline NodeConfig makeDefaultCourtyardConfig() {
    NodeConfig cfg{};
    cfg.nodeId = NodeId::Courtyard;
    cfg.tank.shape = TankShape::Rectangular;
    cfg.tank.mountMode = SensorMountMode::SubmersibleBottom;
    cfg.tank.widthCm = 100.0f;
    cfg.tank.lengthCm = 150.0f;
    cfg.tank.maxDepthCm = 100.0f;
    cfg.tank.mountHeightCm = 0.0f;
    return cfg;
}

}  // namespace water_core

#endif  // WATER_CORE_CONFIG_H
