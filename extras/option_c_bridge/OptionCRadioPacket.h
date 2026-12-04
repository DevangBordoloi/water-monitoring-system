#ifndef WATER_MONITOR_OPTION_C_RADIO_PACKET_H
#define WATER_MONITOR_OPTION_C_RADIO_PACKET_H

#include <cstdint>

namespace option_c_bridge {

static constexpr std::uint16_t kPacketMagic = 0x574DU;  // "WM"
static constexpr std::uint8_t  kPacketVersion = 1U;

#pragma pack(push, 1)
struct WaterBridgePacket {
    std::uint16_t magic = kPacketMagic;
    std::uint8_t  version = kPacketVersion;
    std::uint8_t  nodeId = 0U;            // 0 = Roof, 1 = Courtyard

    float         depthCm = 0.0f;
    float         fillPercent = 0.0f;
    float         volumeLiters = 0.0f;
    float         batteryVolts = 0.0f;
    float         batterySocPct = 0.0f;

    std::uint16_t sensorStatusMask = 0U;
    std::uint8_t  resetReason = 0U;
    std::uint8_t  alertMask = 0U;         // bit0=lowWater, bit1=tankFull, bit2=lowBattery, bit3=sensorFault
    std::uint8_t  checksumXor = 0U;
};
#pragma pack(pop)

inline std::uint8_t computePacketXor(const WaterBridgePacket& pkt) {
    const auto* bytes = reinterpret_cast<const std::uint8_t*>(&pkt);
    std::uint8_t x = 0U;
    for (std::size_t i = 0U; i < sizeof(WaterBridgePacket) - 1U; ++i) {
        x ^= bytes[i];
    }
    return x;
}

}  // namespace option_c_bridge

#endif  // WATER_MONITOR_OPTION_C_RADIO_PACKET_H
