# ESP32-C3 Pinout, Assembly Instructions & Field Deployment Guide

This guide covers the canonical GPIO pin mapping on the **ESP32-C3 SuperMini (`U1`)**, strapping-pin rules, USB flashing safety with `SW1`, waterproof enclosure assembly with an **ePTFE (Gore) breathable vent** for submersible hydrostatic sensors, and pre-deployment bench checks. Scope is monitoring and alerts only (no water pump control and no ESP-NOW bridge).

---

## 1. Canonical ESP32-C3 SuperMini (`U1`) GPIO Pinout Table

The pin assignments below match [hardware/schematic_updated.json](../hardware/schematic_updated.json), [hardware/pcb_updated.json](../hardware/pcb_updated.json), and [src/Esp32Hal.h](../src/Esp32Hal.h):

| `U1` Pin | GPIO Name | Net Name | Connected Component & Pin | Direction / Level | Function & Deep-Sleep Behavior |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `U1.9` | `GPIO0` | `UART_TX_ESP` | `U3.3` (`RX`) | Output (`3.3V` TTL) | `Serial1` TX to water sensor; set to High-Z `INPUT` before turning `Q1` OFF |
| `U1.10` | `GPIO1` | `UART_RX_ESP` | `U3.2` (`TX`) | Input (`3.3V` TTL) | `Serial1` RX from water sensor; set to High-Z `INPUT` before turning `Q1` OFF |
| `U1.1` | `GPIO5` | `SENSOR_PWR_EN_N` | `R1` (`100Ω`) -> `Q1.1` (`Gate`) | Output (Active-LOW) | Drives `Q1` (`AO3401A`): `LOW` = `U3` ON, `HIGH` = `U3` OFF (latched via `gpio_hold_en` in deep sleep) |
| `U1.2` | `GPIO6` | `I2C_SDA` | `U6.8` (`SDA`) + `R3` (`4.7kΩ` to `3V3`) | Open-Drain I/O | `Wire` I2C data line to `MAX17048G+T10` (`0x36`) |
| `U1.3` | `GPIO7` | `I2C_SCL` | `U6.7` (`SCL`) + `R4` (`4.7kΩ` to `3V3`) | Open-Drain Output | `Wire` I2C clock line to `MAX17048G+T10` (`0x36`) (`100 kHz`) |
| `U1.14` | `3V3` | `3V3` | `U7.5` (`VOUT`), `Q1.2`, `R2..R4`, `C1..C3` | Power Input (`3.3V`) | Regulated `3.3V` rail from external low-$I_q$ LDO `U7` (`XC6220B331MR-G`) |
| `U1.15` | `GND` | `GND` | Common Ground (`H1.2/3`, `H2.2`, `U3.4`, `U6.1/4/6/9`, `U7.2`) | Ground (`0V`) | Unified star ground across charger, BMS `P-`, MCU, fuel gauge, and sensor |
| `U1.16` | `5V` | `NC` | Unconnected (`NC`) | Unused | Kept isolated from `P+` so USB-C `5V` can never back-feed the battery |

---

## 2. Reserved & Strapping GPIOs (Intentionally Unused / `NC`)

To ensure deterministic boot and zero I2C/UART bus glitches on wake from deep sleep, the following ESP32-C3 pins are intentionally left **unconnected (`NC`)** in both the schematic/PCB and firmware:

- **`GPIO2` (`U1.11`), `GPIO8` (`U1.4`), and `GPIO9` (`U1.5`):** ESP32-C3 hardware boot-strapping pins (`GPIO8` must be HIGH and `GPIO9` controls SPI boot vs. download mode). Keeping them unconnected avoids accidental boot-mode lockups if an external peripheral pulls a line low during power-up.
- **`GPIO20` (`U1.7` / `U0RXD`) and `GPIO21` (`U1.8` / `U0TXD`):** ESP32-C3 default ROM UART0 pins. Note that `GPIO21` emits ROM bootloader messages on every deep-sleep wake; routing I2C on `GPIO6` (SDA) and `GPIO7` (SCL) instead of `GPIO20`/`GPIO21` prevents false start/stop conditions on the `MAX17048` (`0x36`) I2C bus.
- **`GPIO3` (`U1.12`), `GPIO4` (`U1.13`), and `GPIO10` (`U1.6`):** Unused spare GPIOs left `NC`.

---

## 3. Physical Assembly, Capillary Venting & Rooftop Mounting

### A. Mandatory ePTFE (Gore) Breather Vent for Hydrostatic Sensor Cables
- Submersible hydrostatic water level probes (`U3`) carry a narrow **atmospheric reference capillary vent tube** inside the sensor jacket alongside the power and UART wires.
- **Do NOT seal the enclosure airtight without a breather:** If the capillary tube opening inside your electronics box is hermetically sealed without pressure equalization, diurnal temperature swings inside the box will pressurize the internal air volume and introduce large false water-depth drifts.
- **Solution:** Terminate the sensor cable inside an IP65/IP67 polycarbonate enclosure through a bottom-facing PG7/M12 cable gland with a drip loop, keep the capillary tube opening dry inside the box (with a small silica-gel desiccant packet), and install an **IP67 ePTFE (Gore-Tex membrane) pressure-equalization vent plug** on the shaded bottom/side wall of the enclosure.

### B. USB-C Firmware Flashing & Battery Disconnect Switch (`SW1`)
- Although low-$V_F$ Schottky diode `D1` (`B220A`) and the `3.3V` LDO `U7` block reverse current from reaching battery `P+`, always flip the physical battery disconnect switch **`SW1` to OFF** before plugging a USB-C cable into `U1` for firmware flashing or serial debugging.
- For ultra-low deep-sleep current (`< 50 µA`), desolder or carefully remove the onboard continuous `PWR` LED on the ESP32-C3 SuperMini (`U1`).

### C. Pre-Deployment 2.4 GHz Home Wi-Fi RSSI Check
- Stand at both the **Roof** tank and **Courtyard** tank with a smartphone Wi-Fi analyzer connected to your 1st-floor 2.4 GHz router.
- Target an RSSI better than **`-75 dBm`** at the mounting position. Mount the enclosure away from metal tank walls and orient the ESP32-C3 antenna end clear of battery `U5` and solar wiring.

---

## 4. Step-by-Step Bench Verification Checklist

1. **Unpowered Continuity & Polarity Check:**
   - Confirm continuity between `H1.2 (Solar-)`, `H1.3 (BAT-)`, `H2.2 (P-)`, `U1.15 (GND)`, `U3.4 (GND)`, `U6.1/4/6/9`, and `U7.2`.
   - Confirm `U1.16 (5V)` has **infinite resistance (open circuit)** to `P+` (`H2.1`) and `3V3` (`U1.14`).
2. **LDO & Fuel Gauge Power-Up:**
   - Connect battery `U5` (`18650 3.7V 3000mAh`) to `H2` (`B+`/`B-`) and close `SW1`.
   - Verify `3.30V ± 0.05V` on `U1.14 (3V3)` and verify `MAX17048` responds at I2C address `0x36` on `GPIO6`/`GPIO7`.
3. **High-Side Sensor Switch & Pre-Sleep Isolation Check:**
   - When active (`GPIO5 = LOW`), verify `U3.1 (VCC)` reads `3.3V`.
   - When entering deep sleep (`GPIO0`/`GPIO1` set to High-Z `INPUT`, then `GPIO5 = HIGH` held via `gpio_hold_en`), verify `U3.1 (VCC)` drops to **`0.00V`** and total battery sleep current settles below `100 µA`.
