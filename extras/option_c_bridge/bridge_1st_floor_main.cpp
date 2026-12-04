// Option C: 1st-Floor Indoor USB-C ESP32-C3 Bridge Firmware
// Hardware Schematic: hardware/schematic_option_c_bridge.json (Layout_OptionC_Bridge.jpeg)
//
// Plugs into any 5V USB phone charger on the 1st floor next to your Home Wi-Fi router.
// Receives 28-byte long-range radio packets from both the Roof and Courtyard solar tank nodes
// and pushes their telemetry and alert events directly to Blynk IoT over 1st-floor Wi-Fi.

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#if __has_include("../../src/secrets.h")
#include "../../src/secrets.h"
#else
#include "../../src/secrets.h.example"
#endif

#include <BlynkSimpleEsp32.h>
#include "OptionCRadioPacket.h"

static volatile bool s_hasPendingPacket = false;
static option_c_bridge::WaterBridgePacket s_latestPacket{};
static volatile int s_lastPacketRssiDbm = -70;

static void onDataRecv(const uint8_t* /*mac*/, const uint8_t* incomingData, int len) {
    if (incomingData == nullptr || len != static_cast<int>(sizeof(option_c_bridge::WaterBridgePacket))) {
        return;
    }
    option_c_bridge::WaterBridgePacket pkt{};
    memcpy(&pkt, incomingData, sizeof(pkt));
    if (pkt.magic != option_c_bridge::kPacketMagic ||
        pkt.version != option_c_bridge::kPacketVersion ||
        pkt.checksumXor != option_c_bridge::computePacketXor(pkt)) {
        return;
    }
    s_latestPacket = pkt;
    s_hasPendingPacket = true;
}

void setup() {
    Serial.begin(115200);
    WiFi.mode(WIFI_AP_STA);
    esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_11B | WIFI_PROTOCOL_11G | WIFI_PROTOCOL_11N | WIFI_PROTOCOL_LR);

    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    const uint32_t startMs = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < 15000U) {
        delay(100);
    }

    Serial.print("1st-Floor Bridge MAC Address: ");
    Serial.println(WiFi.macAddress());
    Serial.print("1st-Floor Wi-Fi Channel: ");
    Serial.println(WiFi.channel());

    if (esp_now_init() == ESP_OK) {
        esp_now_register_recv_cb(onDataRecv);
    }

    Blynk.config(BLYNK_AUTH_TOKEN, "blynk.cloud", 80);
    Blynk.connect(8000U);
}

void loop() {
    Blynk.run();

    if (s_hasPendingPacket && Blynk.connected()) {
        s_hasPendingPacket = false;
        const option_c_bridge::WaterBridgePacket pkt = s_latestPacket;

        // Forward Roof (nodeId=0 -> V0..V7) or Courtyard (nodeId=1 -> V10..V17 or second device)
        const int baseVpin = (pkt.nodeId == 1U) ? 10 : 0;
        Blynk.virtualWrite(baseVpin + 0, pkt.depthCm);
        Blynk.virtualWrite(baseVpin + 1, pkt.fillPercent);
        Blynk.virtualWrite(baseVpin + 2, pkt.volumeLiters);
        Blynk.virtualWrite(baseVpin + 3, pkt.batteryVolts);
        Blynk.virtualWrite(baseVpin + 4, pkt.batterySocPct);
        Blynk.virtualWrite(baseVpin + 5, static_cast<int>(WiFi.RSSI()));
        Blynk.virtualWrite(baseVpin + 6, static_cast<int>(pkt.sensorStatusMask));
        Blynk.virtualWrite(baseVpin + 7, static_cast<int>(pkt.nodeId));

        if (pkt.alertMask & 0x01U) Blynk.logEvent("low_water", "Water level below low threshold");
        if (pkt.alertMask & 0x02U) Blynk.logEvent("tank_full", "Tank level reached full threshold");
        if (pkt.alertMask & 0x04U) Blynk.logEvent("low_battery", "Solar node battery low");
        if (pkt.alertMask & 0x08U) Blynk.logEvent("sensor_fault", "Water level UART sensor fault");
    }
    delay(10);
}
