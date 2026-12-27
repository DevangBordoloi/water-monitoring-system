# Running the ESP32-C3 Firmware in VS Code + Wokwi Simulator

This repository includes a complete, ready-to-run **Wokwi for VS Code** simulation with compiled WebAssembly custom chips (`wokwi/chips/*.chip.wasm`) for both the **`U3` `3.3V` TTL UART Water Level Sensor** and the **`U6` `MAX17048` (`0x36`) I2C Fuel Gauge**, wired to the exact canonical ESP32-C3 GPIOs (`GPIO0`, `GPIO1`, `GPIO5`, `GPIO6`, `GPIO7`).

---

## Quick Start (3 Steps)

### 1. Install the Free Wokwi Extension in VS Code
1. Open this folder (`Water Monitoring System`) in **VS Code**.
2. Install the **Wokwi Simulator** extension (`wokwi.wokwi-vscode`) from the Extensions Marketplace.
3. Activate a free personal Wokwi license (`F1` → `Wokwi: Request a new License`).

### 2. Build the Wokwi Simulation Firmware
Open a terminal in VS Code and build the Roof (or Courtyard) Wokwi environment:
```powershell
pio run -e wokwi_roof
```
*(To test the Courtyard rectangular tank profile instead, run `pio run -e wokwi_courtyard` and update `firmware` / `elf` in [wokwi.toml](../wokwi.toml) from `wokwi_roof` to `wokwi_courtyard`.)*

- **Live Blynk Cloud Testing (Optional):** Copy [src/secrets.h.example](../src/secrets.h.example) to `src/secrets.h` and paste your real `BLYNK_AUTH_TOKEN_ROOF`. Wokwi automatically connects via `Wokwi-GUEST` Wi-Fi and pushes `V0–V7` + alert events straight to your real **Blynk mobile app**!
- **Offline / No-Token Testing:** If you haven't set up Blynk yet, leave `src/secrets.h` absent — the firmware automatically logs every reading and alert to the Wokwi Serial Monitor.

### 3. Start the Simulator & Test Interactive Sliders
1. Press **`F1`** in VS Code and run **`Wokwi: Start Simulator`** (or open [diagram.json](../diagram.json)).
2. Watch the **Green LED (`Q1 Sensor PWR`)** wired to **`GPIO5`** (active-LOW):
   - Lights **ON** for ~400–700 ms while `U3` is powered and sending 5 UART frames.
   - Turns **OFF** cleanly *before* Wi-Fi connects and stays **OFF** throughout deep sleep (`10 s` normal / `20 s` low-battery in Wokwi).
3. **Click either custom chip on the diagram** to open its interactive sliders:
   - **`u3_sensor` (`U3 UART Water Level Sensor`):**
     - **Water Depth (`0–120 cm`):** Drag below `24 cm` (`< 20%`) to trigger `low_water`; drag above `114 cm` (`> 95%`) to trigger `tank_full`.
     - **Fault Mode (`0=OK`, `1=BadSum`, `2=Silent`):** Set to `1` or `2` to verify `sensor_fault` detection and safe deep-sleep recovery.
   - **`u6_max17048` (`MAX17048 Fuel Gauge 0x36`):**
     - **Battery Voltage (`2.8–4.2 V`)** & **Battery SOC (`0–100%`):** Drag SOC below `20%` (or voltage below `3.45 V`) to trigger `low_battery` and watch deep sleep automatically extend from `10 s` to `20 s`.
     - **I2C Fault (`0=OK`, `1=NACK`):** Set to `1` to verify graceful I2C NACK handling.

---

## Recompiling Custom Chips (Only Needed If You Edit `.chip.c`)
Pre-compiled binaries ([max17048.chip.wasm](../wokwi/chips/max17048.chip.wasm) and [water_sensor_uart.chip.wasm](../wokwi/chips/water_sensor_uart.chip.wasm)) are already included. If you modify the C source, rebuild them with:
```powershell
powershell -ExecutionPolicy Bypass -File wokwi/build_chips.ps1
```
