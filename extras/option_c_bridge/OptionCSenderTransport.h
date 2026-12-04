#ifndef WATER_MONITOR_OPTION_C_SENDER_TRANSPORT_H
#define WATER_MONITOR_OPTION_C_SENDER_TRANSPORT_H

// Drop-in water_core::ITelemetryTransport implementation for Option C:
// Sends a 28-byte packet from the Roof or Courtyard solar node to the
// 1st-Floor Indoor USB-C ESP32-C3 Bridge in ~30 ms using Espressif Long-Range (LR)
// connectionless 2.4 GHz radio frames (no router DHCP/handshake needed on the roof).

#include <cstring>
#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "OptionCRadioPacket.h"
#include "water_core/ITelemetryTransport.h"

namespace option_c_bridge {

class OptionCSenderTransport final : public water_core::ITelemetryTransport {
public:
    explicit OptionCSenderTransport(const std::uint8_t bridgeMac[6], std::uint8_t wifiChannel = 1U)
        : channel_(wifiChannel) {
        std::memcpy(bridgeMac_, bridgeMac, 6U);
    }

    bool connect(std::uint32_t timeoutMs) override {
        if (timeoutMs == 0U) {
            return false;
        }
        WiFi.persistent(false);
        WiFi.mode(WIFI_STA);
        // Enable Espressif Long-Range (LR) + 11b/g/n protocol for concrete roof penetration
        esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_11B | WIFI_PROTOCOL_11G | WIFI_PROTOCOL_11N | WIFI_PROTOCOL_LR);
        esp_wifi_set_channel(channel_, WIFI_SECOND_CHAN_NONE);

        if (esp_now_init() != ESP_OK) {
            return false;
        }
        esp_now_peer_info_t peer{};
        std::memcpy(peer.peer_addr, bridgeMac_, 6U);
        peer.channel = channel_;
        peer.encrypt = false;
        if (!esp_now_is_peer_exist(bridgeMac_)) {
            if (esp_now_add_peer(&peer) != ESP_OK) {
                return false;
            }
        }
        initialized_ = true;
        return true;
    }

    bool publish(const water_core::TelemetryReading& reading,
                 const water_core::AlertFlags& alerts) override {
        if (!initialized_) {
            return false;
        }
        WaterBridgePacket pkt{};
        pkt.nodeId           = static_cast<std::uint8_t>(reading.nodeId);
        pkt.depthCm          = reading.depthCm;
        pkt.fillPercent      = reading.fillPercent;
        pkt.volumeLiters     = reading.volumeLiters;
        pkt.batteryVolts     = reading.batteryVolts;
        pkt.batterySocPct    = reading.batterySocPct;
        pkt.sensorStatusMask = reading.sensorStatusMask;
        pkt.resetReason      = reading.resetReason;
        pkt.alertMask        = static_cast<std::uint8_t>(
            (alerts.lowWater ? 0x01U : 0U) |
            (alerts.tankFull ? 0x02U : 0U) |
            (alerts.lowBattery ? 0x04U : 0U) |
            (alerts.sensorFault ? 0x08U : 0U));
        pkt.checksumXor      = computePacketXor(pkt);

        const esp_err_t err = esp_now_send(
            bridgeMac_,
            reinterpret_cast<const std::uint8_t*>(&pkt),
            sizeof(pkt));
        ::delay(25);  // Allow MAC ACK completion before deep sleep
        return (err == ESP_OK);
    }

    void disconnect() override {
        if (initialized_) {
            esp_now_deinit();
            initialized_ = false;
        }
    }

private:
    std::uint8_t bridgeMac_[6]{};
    std::uint8_t channel_ = 1U;
    bool initialized_ = false;
};

}  // namespace option_c_bridge

#endif  // WATER_MONITOR_OPTION_C_SENDER_TRANSPORT_H
