#ifndef WATER_CORE_I_TELEMETRY_TRANSPORT_H
#define WATER_CORE_I_TELEMETRY_TRANSPORT_H

#include <cstdint>
#include "water_core/Config.h"

namespace water_core {

struct TelemetryReading {
    NodeId nodeId = NodeId::Roof;

    // Water level metrics
    float depthCm = 0.0f;
    float fillPercent = 0.0f;
    float volumeLiters = 0.0f;
    bool waterReadingValid = false;

    // Fuel gauge (MAX17048) metrics
    float batteryVolts = 0.0f;
    float batterySocPct = 0.0f;
    bool batteryReadingValid = false;

    // Link & diagnostics
    std::int32_t rssiDbm = 0;
    std::uint16_t sensorStatusMask = 0U;
    std::uint8_t resetReason = 0U;
    std::uint32_t wakeDurationMs = 0U;
};

struct AlertFlags {
    bool lowWater = false;
    bool tankFull = false;
    bool lowBattery = false;
    bool sensorFault = false;

    bool anyActive() const noexcept {
        return lowWater || tankFull || lowBattery || sensorFault;
    }
};

class ITelemetryTransport {
public:
    virtual ~ITelemetryTransport() = default;
    ITelemetryTransport(const ITelemetryTransport&) = delete;
    ITelemetryTransport& operator=(const ITelemetryTransport&) = delete;

    // Connects to backend within timeoutMs (transport-level, after INetworkClient connects).
    virtual bool connect(std::uint32_t timeoutMs) = 0;

    // Publishes telemetry reading and evaluated alert flags.
    virtual bool publish(const TelemetryReading& reading, const AlertFlags& alerts) = 0;

    virtual void disconnect() = 0;

protected:
    ITelemetryTransport() = default;
};

}  // namespace water_core

#endif  // WATER_CORE_I_TELEMETRY_TRANSPORT_H
