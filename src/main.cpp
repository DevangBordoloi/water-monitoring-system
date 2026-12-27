#include <Arduino.h>
#include <cstring>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.h.example"
#endif

#include "BlynkTransport.h"
#include "Esp32Hal.h"
#include "node_profiles.h"
#include "water_core/NodeRunner.h"

// Persist previous alert state in RTC slow memory across deep-sleep cycles for hysteresis & rising-edge alerts
RTC_DATA_ATTR static water_core::AlertFlags s_rtcPrevAlerts{};

#if defined(WOKWI_SIM)
namespace {

bool isPlaceholderToken(const char* tok) {
    return (tok == nullptr || tok[0] == '\0' || std::strstr(tok, "PLACEHOLDER") != nullptr);
}

// Wraps BlynkTransport in Wokwi simulation to print full telemetry & alerts to the Wokwi Serial Monitor,
// and forwards to real blynk.cloud whenever a real Blynk Auth Token is configured in src/secrets.h.
class WokwiLoggingTransport final : public water_core::ITelemetryTransport {
public:
    WokwiLoggingTransport(water_core::ITelemetryTransport& inner, bool forwardToBlynk)
        : inner_(inner), forwardToBlynk_(forwardToBlynk) {}

    bool connect(std::uint32_t timeoutMs) override {
        if (!forwardToBlynk_) {
            Serial.println("[WOKWI] Placeholder Blynk token detected -> logging locally (set src/secrets.h to push to blynk.cloud).");
            return true;
        }
        const bool ok = inner_.connect(timeoutMs);
        Serial.printf("[WOKWI] Blynk.cloud connect: %s\r\n", ok ? "OK" : "FAILED/TIMEOUT");
        return ok;
    }

    bool publish(const water_core::TelemetryReading& r, const water_core::AlertFlags& a) override {
        Serial.println("========== [WOKWI TELEMETRY CYCLE] ==========");
        Serial.printf("Node:       %s\r\n", (r.nodeId == water_core::NodeId::Courtyard) ? "Courtyard" : "Roof");
        Serial.printf("Water:      %.1f cm | %.1f%% | %.1f L (valid=%s, mask=0x%04X)\r\n",
                      r.depthCm, r.fillPercent, r.volumeLiters,
                      r.waterReadingValid ? "true" : "false",
                      static_cast<unsigned>(r.sensorStatusMask));
        Serial.printf("Battery:    %.3f V | %.1f%% SOC (valid=%s)\r\n",
                      r.batteryVolts, r.batterySocPct,
                      r.batteryReadingValid ? "true" : "false");
        Serial.printf("Wi-Fi RSSI: %ld dBm\r\n", static_cast<long>(r.rssiDbm));
        Serial.printf("Alerts:     low_water=%d tank_full=%d low_battery=%d sensor_fault=%d\r\n",
                      a.lowWater ? 1 : 0, a.tankFull ? 1 : 0,
                      a.lowBattery ? 1 : 0, a.sensorFault ? 1 : 0);
        Serial.println("=============================================");
        Serial.flush();

        if (!forwardToBlynk_) {
            return true;
        }
        const bool ok = inner_.publish(r, a);
        Serial.printf("[WOKWI] Blynk.cloud publish: %s\r\n", ok ? "OK" : "FAILED");
        Serial.flush();
        return ok;
    }

    void disconnect() override {
        if (forwardToBlynk_) {
            inner_.disconnect();
        }
    }

private:
    water_core::ITelemetryTransport& inner_;
    bool forwardToBlynk_ = false;
};

}  // namespace
#endif  // WOKWI_SIM

void setup() {
    water_core::NodeConfig config = node_profiles::makeActiveNodeProfile();

#if defined(WOKWI_SIM)
    Serial.begin(115200);
    delay(100);
    Serial.println("\r\n[WOKWI] Solar Water Monitoring Node booting...");
    // Shorten deep-sleep intervals in Wokwi so slider changes appear every 10s (20s on low battery)
    config.normalSleepSeconds = 10U;
    config.lowBatterySleepSeconds = 20U;
    config.faultSleepSeconds = 10U;
    const char* wifiSsid = "Wokwi-GUEST";
    const char* wifiPass = "";
#else
    const char* wifiSsid = WIFI_SSID;
    const char* wifiPass = WIFI_PASSWORD;
#endif

    esp32_hal::Esp32GpioController gpio;
    esp32_hal::Esp32UartPort uart(Serial1);
    esp32_hal::Esp32I2cBus i2c(Wire);
    esp32_hal::Esp32Clock clock;
    esp32_hal::Esp32NetworkClient network(wifiSsid, wifiPass);
    esp32_hal::Esp32PowerSleepController powerSleep;
    const water_core::AlertFlags prevAlerts = s_rtcPrevAlerts;
    blynk_transport::BlynkTransport blynkTransport(
        BLYNK_AUTH_TOKEN,
        "blynk.cloud",
        80U,
        &prevAlerts,
        &s_rtcPrevAlerts);

#if defined(WOKWI_SIM)
    WokwiLoggingTransport simTransport(blynkTransport, !isPlaceholderToken(BLYNK_AUTH_TOKEN));
    water_core::ITelemetryTransport& activeTransport = simTransport;
#else
    water_core::ITelemetryTransport& activeTransport = blynkTransport;
#endif

    // Initialize I2C bus on canonical GPIO6 (SDA) / GPIO7 (SCL) for MAX17048 (0x36)
    (void)i2c.begin(config.pins.i2cSdaPin, config.pins.i2cSclPin, config.pins.i2cClockHz);

    water_core::NodeRunner runner(
        config,
        gpio,
        uart,
        i2c,
        clock,
        network,
        powerSleep,
        activeTransport);

    const std::uint8_t resetReason = powerSleep.getResetReason();
    const water_core::CycleResult result = runner.runWakeCycle(resetReason, prevAlerts);

    // Fallback persistence in case enterDeepSleep returns in stub/test environments
    s_rtcPrevAlerts = result.alerts;
}

void loop() {
    // Execution never reaches loop() on hardware because NodeRunner enters ESP32-C3 deep sleep.
}
