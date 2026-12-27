# Solar-Powered Water Level Monitoring System (ESP32-C3 + EasyEDA + Blynk IoT)

A dual-node (**Roof** overhead tank and **Courtyard** underground/ground sump tank) solar-powered water level and battery monitoring system built on the **ESP32-C3 SuperMini (`U1`)**. Both nodes connect directly over 2.4 GHz Home Wi-Fi to **Blynk IoT** on your 1st-floor router. Scope is strictly **monitoring and alerts only** (no water pump control and no ESP-NOW bridge firmware).

The firmware architecture separates hardware-agnostic C++17 domain logic (`lib/water_core`) from the ESP32-C3 Arduino HAL (`src/Esp32Hal.*`) and the telemetry backend (`water_core::ITelemetryTransport` implemented by `src/BlynkTransport.*`), enabling drop-in future migration to a custom web app.

---

## Repository Structure

- [Layout.jpeg](Layout.jpeg) — Original baseline schematic image (read-only reference).
- [Layout_Updated.jpeg](Layout_Updated.jpeg) — Updated EasyEDA schematic image for the **Roof & Courtyard Solar Tank Nodes (`x2`)**, including the **Option A (External IPEX / 31mm Whip Antenna)** and **Option C (1st-Floor USB Bridge)** situation selector panel.
- [Layout_OptionC_Bridge.jpeg](Layout_OptionC_Bridge.jpeg) — EasyEDA schematic image for the optional **Option C 1st-Floor Indoor USB-C ESP32-C3 Bridge** (used only if rooftop Wi-Fi signal is below `-82 dBm`).
- `hardware/`
  - [hardware/schematic_updated.json](hardware/schematic_updated.json) — EasyEDA Standard (`docType: "1"`) schematic incorporating all 6 critical circuit fixes plus Option A/C annotations.
  - [hardware/pcb_updated.json](hardware/pcb_updated.json) — EasyEDA Standard (`docType: "3"`) 2-layer routed PCB layout synchronized with the updated schematic.
  - [hardware/schematic_option_c_bridge.json](hardware/schematic_option_c_bridge.json) — EasyEDA Standard (`docType: "1"`) schematic for the Option C 1st-Floor Indoor USB-C Bridge.
- `lib/water_core/` — Pure C++17 core library (zero Arduino/ESP32 headers):
  - `UartWaterSensor` (`3.3V` TTL UART frame sync, `Sum8`/`XOR` checksum validation, 5-sample median filter, outlier rejection)
  - `TankCalibration` (Vertical cylinder, rectangular, and horizontal cylinder depth `cm`, fill `%`, and volume `Liters`)
  - `Max17048Driver` (`0x36` I2C fuel gauge `VCELL`, `SOC%`, `VERSION`, and `ATHD` alert threshold)
  - `AlertEvaluator` (`low_water`, `tank_full`, `low_battery`, `sensor_fault` with hysteresis)
  - `PowerSequencer` (deep-sleep GPIO hold release/engage, high-side `Q1` `AO3401A` switching, pre-sleep `GPIO0`/`GPIO1` high-Z isolation, adaptive sleep duration)
  - `NodeRunner` & `ITelemetryTransport` (deterministic wake cycle with bounded Wi-Fi and publish timeouts)
- `src/` — ESP32-C3 target firmware:
  - [src/main.cpp](src/main.cpp) — Deep-sleep wake entry point with RTC slow-memory alert hysteresis.
  - [src/Esp32Hal.h](src/Esp32Hal.h) / [src/Esp32Hal.cpp](src/Esp32Hal.cpp) — Hardware adapters (`GPIO0`, `GPIO1`, `GPIO5`, `GPIO6`, `GPIO7`, `0x36` I2C, bounded `WiFi.begin`).
  - [src/BlynkTransport.h](src/BlynkTransport.h) / [src/BlynkTransport.cpp](src/BlynkTransport.cpp) — Non-blocking `Blynk.config()` + `Blynk.connect()` adapter implementing `ITelemetryTransport`.
  - [src/node_profiles.h](src/node_profiles.h) — Compile-time and runtime profiles for the **Roof** and **Courtyard** nodes.
  - [src/secrets.h.example](src/secrets.h.example) — Credential template for Wi-Fi and Blynk IoT tokens.
- `docs/`
  - [docs/HARDWARE_AND_BOM.md](docs/HARDWARE_AND_BOM.md) — Circuit fixes, battery/solar/thermal engineering recommendations, $R_{CS}$ charge current math, and complete 22-part BOM.
  - [docs/PINOUT_AND_ASSEMBLY.md](docs/PINOUT_AND_ASSEMBLY.md) — GPIO pinout table, ESP32-C3 strapping pin avoidance, ePTFE capillary vent assembly, and bench verification checklist.
  - [docs/BLYNK_AND_CALIBRATION.md](docs/BLYNK_AND_CALIBRATION.md) — Blynk IoT datastreams (`V0..V7`), event codes, wet/dry field calibration guide, and custom web app migration guide.
  - [docs/WIFI_ALTERNATIVES_A_AND_C.md](docs/WIFI_ALTERNATIVES_A_AND_C.md) — Situation selector guide for choosing **Default Direct Wi-Fi**, **Option A (External 2.4 GHz IPEX/Whip Antenna)**, or **Option C (1st-Floor USB-C Bridge in `extras/option_c_bridge/`)** once you test your rooftop signal at home.
  - [docs/WOKWI_SIMULATION.md](docs/WOKWI_SIMULATION.md) — Run your exact PlatformIO ESP32-C3 firmware in **VS Code + Wokwi Simulator** using [wokwi.toml](wokwi.toml), [diagram.json](diagram.json), and pre-compiled custom WASM chips (`wokwi/chips/`) with live Water Depth & Battery SOC sliders.
- `scripts/` & `test/`
  - [scripts/verify_easyeda.py](scripts/verify_easyeda.py) — Standalone EasyEDA schematic and PCB DRC/netlist verifier.
  - [scripts/run_native_tests.ps1](scripts/run_native_tests.ps1) — Native Windows CMake + MSVC + CTest runner for `lib/water_core`.
  - `test/native/` — Host C++17 unit test suite.
  - `test/eda/` & `test/e2e/` — Automated Pytest EDA and 4-tier end-to-end verification suites.

---

## Quick-Start Build & Verification Commands

### 1. Configure Credentials
Copy [src/secrets.h.example](src/secrets.h.example) to `src/secrets.h` and fill in your 1st-floor 2.4 GHz Home Wi-Fi SSID/password and Blynk IoT device tokens for the Roof and Courtyard nodes.

### 2. Build ESP32-C3 Firmware (PlatformIO)
```powershell
# Compile Roof tank node firmware (.pio/build/roof/firmware.bin)
pio run -e roof

# Compile Courtyard tank node firmware (.pio/build/courtyard/firmware.bin)
pio run -e courtyard
```

### 3. Run Native C++17 Core Unit Tests (CMake + CTest)
```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_native_tests.ps1
```
Or invoke CMake directly inside a Visual Studio x64 Developer Prompt:
```powershell
cmake -S . -B build/native -G Ninja
cmake --build build/native
ctest --test-dir build/native --output-on-failure
```

### 4. Verify EasyEDA Schematic & PCB Layout and Run Full E2E Tests
```powershell
python scripts/verify_easyeda.py
pytest test/eda test/e2e -v
```

