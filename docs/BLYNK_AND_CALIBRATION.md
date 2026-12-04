# Blynk IoT Setup, Field Calibration & Custom Web App Migration Guide

This guide covers configuring **Blynk IoT** for both the **Roof** and **Courtyard** solar water-monitoring nodes, tuning the `3.3V` TTL UART sensor protocol and wet/dry tank calibration in [src/node_profiles.h](../src/node_profiles.h), and migrating to a **Custom Web App** via the `water_core::ITelemetryTransport` interface. Scope is monitoring and alerts only (no water pump control and no ESP-NOW bridge).

---

## 1. Blynk IoT Template, Datastreams & Alert Events Setup

### A. Create the Blynk Template & Two Devices
1. Log into the Blynk Console (`blynk.cloud`) and create a new Template named **`Solar Water Monitor`** (`Hardware: ESP32`, `Connection Type: WiFi`).
2. Create **two Devices** from this template (both within the Blynk free-tier 2-device allocation):
   - **Device 1:** `Roof Water Tank` -> copy its Auth Token into `BLYNK_AUTH_TOKEN_ROOF` in `src/secrets.h` (copied from [src/secrets.h.example](../src/secrets.h.example)).
   - **Device 2:** `Courtyard Water Tank` -> copy its Auth Token into `BLYNK_AUTH_TOKEN_COURTYARD` in `src/secrets.h`.

### B. Virtual Pin Datastreams (`V0` – `V7`)
Configure the following Virtual Pin Datastreams in your Blynk Template (matching [src/BlynkTransport.h](../src/BlynkTransport.h)):

| Virtual Pin | Datastream Name | Data Type | Units | Min – Max | Description |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `V0` | `Water Depth` | Double | `cm` | `0` – `300` | Calibrated water depth in centimeters (`depthCm`) |
| `V1` | `Tank Fill` | Double | `%` | `0` – `100` | Tank fill percentage (`fillPercent`, clamped `0%` to `100%`) |
| `V2` | `Water Volume` | Double | `L` | `0` – `5000` | Calculated water volume in liters (`volumeLiters`) |
| `V3` | `Battery Voltage` | Double | `V` | `2.5` – `4.5` | `MAX17048` (`0x36`) cell voltage (`batteryVolts`) |
| `V4` | `Battery SOC` | Double | `%` | `0` – `100` | `MAX17048` State of Charge percentage (`batterySocPct`) |
| `V5` | `WiFi RSSI` | Integer | `dBm` | `-120` – `0` | 1st-floor Home Wi-Fi signal strength at the tank (`rssiDbm`) |
| `V6` | `Sensor Status Mask` | Integer | bitmask | `0` – `65535` | Diagnostic bitmask (`0 = OK`, non-zero indicates UART or I2C fault) |
| `V7` | `Node ID` | Integer | enum | `0` – `1` | Active node identifier (`0 = Roof`, `1 = Courtyard`) |

### C. Blynk Alert Events & Mobile Push Notifications
In your Blynk Template -> **Events** tab, create these four event codes (matching [src/BlynkTransport.h](../src/BlynkTransport.h)) and enable **Push Notifications to Mobile App**:

| Event Code | Event Name | Type | Default Threshold / Trigger Condition | Notification Limit |
| :--- | :--- | :--- | :--- | :--- |
| `low_water` | Low Water Level | Warning | `fillPercent <= 20.0%` (clears above `22.0%` with `2%` hysteresis) | Every 1 hour |
| `tank_full` | Tank Full | Info / Alert | `fillPercent >= 95.0%` (clears below `93.0%` with `2%` hysteresis) | Every 15 minutes |
| `low_battery` | Low Solar Battery | Warning | `batterySocPct <= 20.0%` or `batteryVolts <= 3.45V` (node also switches to 30-min adaptive sleep below `25%` SOC) | Every 6 hours |
| `sensor_fault` | Sensor / Bus Fault | Critical | `waterReadingValid == false` or `sensorStatusMask != 0` (UART timeout, bad checksum, or out-of-range reading) | Every 1 hour |

---

## 2. UART Protocol Configuration & Dry/Wet Field Calibration

All tank dimensions, UART protocol settings, and calibration parameters live in [src/node_profiles.h](../src/node_profiles.h) (backed by `water_core::NodeConfig` in [lib/water_core/include/water_core/Config.h](../lib/water_core/include/water_core/Config.h)).

### A. Configurable `3.3V` TTL UART Protocol (`UartProtocolConfig`)
- **Default Frame Format:** `9600` baud (`8N1`), 4-byte binary frame `[0xFF, DATA_H, DATA_L, SUM8]` where `SUM8 = (0xFF + DATA_H + DATA_L) & 0xFF` and `DATA` is raw water head (or top-down air gap) in millimeters (`mm`).
- **Custom Baud Rate & Checksum Modes:** If your specific `3.3V` TTL UART hydrostatic or ultrasonic module uses `115200` baud or an `XOR` checksum, update `cfg.uart.baudRate = 115200U;` and `cfg.uart.checksumMode = water_core::ChecksumMode::Xor;` in [src/node_profiles.h](../src/node_profiles.h).
- **5-Sample Median & Outlier Filter:** On each wake cycle, the firmware powers `U3` via high-side P-MOSFET `Q1` (`GPIO5 = LOW`), waits `warmUpMs` (`400 ms`), collects `5` valid checksum-verified frames, rejects outliers exceeding `outlierThresholdCm` (`15.0 cm`) from the median, and sets `sensor_fault` if fewer than `minValidSamples` (`3`) valid frames arrive within `totalAcquisitionTimeoutMs` (`3000 ms`).

### B. Step-by-Step Wet & Dry Field Calibration (`TankGeometry`)
1. **Measure Physical Tank Dimensions:**
   - **Roof Tank (`makeRoofProfile()`):** Default is `TankShape::CylinderVertical` with `diameterCm = 110.0f` and `maxDepthCm = 120.0f` (`100%` full capacity $\approx 1140\text{ L}$).
   - **Courtyard Tank (`makeCourtyardProfile()`):** Default is `TankShape::Rectangular` with `lengthCm = 150.0f`, `widthCm = 100.0f`, and `maxDepthCm = 100.0f` (`100%` full capacity $= 1500\text{ L}$).
   - Set `mountMode = SensorMountMode::SubmersibleBottom` for a hydrostatic probe resting on the tank floor (or `SensorMountMode::TopDownDistance` with `mountHeightCm` set to the sensor height above the tank floor if using a top-mounted sensor).
2. **Dry / Zero-Offset Calibration (`0%` Fill Reference):**
   - For a submersible probe sitting in air (`0 cm` water depth) or at a known shallow reference depth $D_{\text{ref}}$, read the raw sensor output $R_{\text{raw}}$ (in `mm`).
   - Set `cfg.tank.zeroOffsetMm` so that `effectiveMm = rawMm * scaleFactor + zeroOffsetMm` equals `0 mm` at `0 cm` water depth (for example, if the probe reads `+15 mm` in dry air, set `zeroOffsetMm = -15.0f`).
3. **Wet / Full-Span Scale Calibration (`100%` Fill Reference):**
   - Submerge the probe at a known water depth (e.g., `100.0 cm` = `1000 mm` in a test column or full tank).
   - Compute `cfg.tank.scaleFactor = actualDepthMm / (rawMm + zeroOffsetMm)` (default `1.0f`) to compensate for specific gravity or transducer slope tolerance.

---

## 3. Migrating from Blynk IoT to a Custom Web App

Because all domain logic in `lib/water_core` (`NodeRunner`, `UartWaterSensor`, `TankCalibration`, `Max17048Driver`, `AlertEvaluator`, `PowerSequencer`) depends only on the pure C++17 `water_core::ITelemetryTransport` interface in [lib/water_core/include/water_core/ITelemetryTransport.h](../lib/water_core/include/water_core/ITelemetryTransport.h), migrating to a Custom Web App (REST/JSON webhook, Supabase, Firebase, or MQTT) requires **zero changes to `lib/water_core`**:

```cpp
#include "water_core/ITelemetryTransport.h"

class CustomWebAppTransport final : public water_core::ITelemetryTransport {
public:
    explicit CustomWebAppTransport(const char* endpointUrl, const char* bearerToken)
        : endpointUrl_(endpointUrl), bearerToken_(bearerToken) {}

    bool connect(std::uint32_t timeoutMs) override {
        // Initialize HTTPS / REST client with bounded timeoutMs
        return (endpointUrl_ != nullptr && timeoutMs > 0U);
    }

    bool publish(const water_core::TelemetryReading& reading,
                 const water_core::AlertFlags& alerts) override {
        // POST JSON payload containing reading.depthCm, reading.fillPercent,
        // reading.volumeLiters, reading.batteryVolts, reading.batterySocPct,
        // reading.rssiDbm, reading.sensorStatusMask, and alerts.{lowWater, tankFull, lowBattery, sensorFault}
        return true;
    }

    void disconnect() override {
        // Close HTTP/TLS socket cleanly before NodeRunner enters deep sleep
    }

private:
    const char* endpointUrl_;
    const char* bearerToken_;
};
```

Then in [src/main.cpp](../src/main.cpp), replace `blynk_transport::BlynkTransport transport(BLYNK_AUTH_TOKEN);` with `CustomWebAppTransport transport("https://your-webapp.example.com/api/telemetry", "YOUR_WEBAPP_TOKEN_PLACEHOLDER");` and pass `transport` into `water_core::NodeRunner`.
