# Hardware Architecture, Solar/Battery Sizing & Complete Bill of Materials (BOM)

This document details the six hardware fixes applied to [hardware/schematic_updated.json](../hardware/schematic_updated.json) and [hardware/pcb_updated.json](../hardware/pcb_updated.json), best-effort battery and solar panel recommendations for the **Roof** and **Courtyard** nodes, charge-current resistor ($R_{CS}$) sizing math, rooftop thermal precautions, and the complete 22-component Bill of Materials. Scope is monitoring and alerts only (no water pump control and no ESP-NOW bridge).

---

## 1. Summary of the Six Hardware Circuit Fixes

1. **Solar Panel (`U4`) Polarity Fixed:** `U4` pin 1 (`+`) connects to `H1` pin 1 (`Solar+`), and `U4` pin 3 (`-`) connects to `H1` pin 2 (`Solar-`) and system `GND` (fixing the reversed solar polarity in the original layout).
2. **Unified System Ground (`GND`):** BMS `H2` pin 2 (`P-`) and CN3791 `H1` pin 3 (`BAT-`) are tied directly to system `GND` alongside `U1.15`, `U3.4`, `U6.1/4/6/9`, `U7.2`, and `C1..C5`, while raw battery cell negative `B-` (`H2.3` to `U5.-`) remains isolated behind the 1S BMS protection FETs.
3. **MAX17048G+T10 (`U6`) Fuel Gauge Wiring & RC Filter:**
   - `CELL` (pin 2) connects directly to `P+` (`H2.1` / `H1.4`) to measure single-cell voltage.
   - `CTG` (pin 1), `QSTRT` (pin 6), `GND` (pin 4), and Exposed Pad `EP` (pin 9) tie directly to `GND`.
   - `VDD` (pin 3) is powered from `P+` through a `1kΩ` series filter resistor (`R5`) decoupled by a `0.1µF` (`0.1uF`) ceramic capacitor (`C4`) to `GND`.
   - I2C (`0x36`) is routed on clean pins `GPIO6` (`U1.2` SDA) and `GPIO7` (`U1.3` SCL) with `4.7kΩ` (`4.7k`) pull-up resistors (`R3`, `R4`) to `3V3`.
4. **High-Side P-MOSFET Sensor Switch (`Q1`, `AO3401A`):**
   - Replaces the low-side N-MOSFET on `U3 GND` with a high-side P-channel MOSFET (`Q1`, `AO3401A` / `SI2301` / `DMG2305UX`) switching `U3` pin 1 (`VCC`) from `3V3`.
   - `Q1` Source (pin 2) connects to `3V3`, Drain (pin 3) feeds `U3.1 (VCC)`, and Gate (pin 1) is pulled up to `3V3` via `R2` (`100kΩ` / `100k`) and driven active-LOW by `U1.1` (`GPIO5`) through `R1` (`100Ω`).
   - `U3` pin 4 (`GND`) ties permanently to system `GND`, and `3.3V` TTL UART signals route to `GPIO0` (`U1.9` TX -> `U3.3` RX) and `GPIO1` (`U1.10` RX <- `U3.2` TX).
5. **USB Back-Feed Isolation (`SW1` + `D1`) & External Low-$I_q$ 3.3V LDO (`U7`) + MLCC Bank:**
   - Physical battery disconnect switch `SW1` and low-$V_F$ `20V 2A` Schottky barrier diode `D1` (`B220A`, alt `MBRS320` / `PMEG2020EJ`; upgraded from `SS14` / `MBR0520` after Ngspice verification) isolate battery `P+` from USB `5V` during firmware flashing (`P+` is never wired to `U1.16 5V`) while keeping `3V3 >= 3.08V` under `400 mA` Wi-Fi bursts down to `3.50V` battery.
   - External low-quiescent, ultra-low-dropout 3.3V 1000mA regulator `U7` (`XC6220B331MR-G`, alt `AP2112K-3.3`) regulates `VIN_LDO` (decoupled by `C5` `10µF` / `10uF`) to a clean `3V3` rail feeding `U1.14`, decoupled by low-leakage X5R/X7R MLCC capacitors `C1` (`47µF` / `47uF`), `C2` (`10µF` / `10uF`), and `C3` (`0.1µF` / `0.1uF`).
6. **CN3791 Charge Current Sizing (`R6` / $R_{CS}$) & Designator Cleanup:**
   - All resistor and capacitor designators follow standard `R1..R6` and `C1..C5` naming.
   - `R6` ($R_{CS} = 0.12\,\Omega$) sets the CN3791 maximum constant charge current to `1.0A` (`0.33C`) for the recommended `18650 3.7V 3000mAh` Li-Ion cell (`U5`).

---

## 2. Best-Effort Battery, Solar Panel & Charge Current ($R_{CS}$) Sizing

### Recommended Primary Cell (`U5`): `18650 3.7V 3000mAh Li-Ion` (or `2500mAh–3500mAh`)
- **Why 18650 over 14500:** An `18650 3.7V 3000mAh` (or `2500mAh`) cell delivers >100 days of dark-sky autonomy at a 10-minute direct Wi-Fi reporting interval (`~17 mAh/day` total budget) and easily absorbs `350–400 mA` ESP32-C3 Wi-Fi transmit bursts with minimal voltage sag.
- **CN3791 Charge Current Formula (`R_CS` / `Rcs` / `R6`):**
  The CN3791 regulates constant charge current using a `120 mV` (`0.12 V`) threshold across `R_CS` ($R_{CS}$, designator `R6`):
  $$I_{CH} = \frac{120\text{ mV}}{R_{CS}}$$
  - **For `18650 3000mAh` (or `2500mAh`) Li-Ion (`U5` default):** Use **`R6` ($R_{CS}$) = `0.12Ω`** (`120 mΩ`, 1%, 0.5W, 1206), giving:
    $$I_{CH} = \frac{120\text{ mV}}{0.12\,\Omega} = 1000\text{ mA} \ (1.0\text{ A} \approx 0.33\text{C})$$
    which is well inside the safe $\le 0.5\text{C}$ fast-charge envelope (`1500 mA`).
  - **Fallback Note if Using an `SVC14500 3.7V 800mAh` Cell:** A small `14500 800mAh` cell has a maximum safe `0.5C` charge current of `400 mA`. Do **not** use a `0.12Ω` sense resistor with a `14500` cell; replace `R6` ($R_{CS}$) with **`0.33Ω`** (`330 mΩ`), limiting charge current to:
    $$I_{CH} = \frac{120\text{ mV}}{0.33\,\Omega} \approx 364\text{ mA} \ (\le 400\text{ mA})$$

### Rooftop Thermal Warning & `LiFePO4` (`3.2V` / `3.6V`) Alternative
- **Thermal Limit (`45°C` vs `55–65°C` Rooftop Enclosure):** Standard `3.7V` NMC Li-Ion cells (`18650` / `14500`) must not be charged above **`45°C`**, whereas an unshaded rooftop enclosure under direct midday sun can reach **`55°C–65°C`**.
- **Mandatory Shading:** Always mount both the Roof and Courtyard electronics enclosures **in the shade directly underneath the tilted solar panel (`U4`)** with a `2–3 cm` air gap for natural convection.
- **High-Temperature Chemistry Alternative (`LiFePO4`):** For extreme summer heat, you can substitute a `3.2V LiFePO4` cell (`18650` or `26650`), which tolerates higher ambient temperatures and 2000+ cycles. **Important Charger Warning:** A `3.2V LiFePO4` cell has a **`3.6V`** full-charge ceiling and must **never** be charged with a `4.2V` CN3791 module; use a dedicated **`3.6V` LiFePO4 MPPT solar charger (`CN3801` or `CN3795` configured for `3.6V`)** if switching to `LiFePO4`.

### Recommended Solar Panel (`U4`): `6V 2W–5W` Monocrystalline Panel
- **Roof Tank Node:** A **`6V 2W` or `6V 3W`** monocrystalline solar panel (`Vmp ≈ 6.0V`, `Voc ≈ 7.2V`, matched to a `6V` MPPT CN3791 module) fully replenishes the daily `~17 mAh` energy budget in under 15 minutes of sunlight.
- **Courtyard Tank Node:** If the Courtyard receives partial shade from surrounding walls, use a **`6V 5W`** monocrystalline panel (or run a 2-conductor 20 AWG cable from the shaded courtyard sump up to a sunny wall bracket).

---

## 3. Complete Bill of Materials (22 Canonical Designators)

Every designator below matches [hardware/schematic_updated.json](../hardware/schematic_updated.json) and [hardware/pcb_updated.json](../hardware/pcb_updated.json) 1-for-1:

| Designator | Value / Part Number | Package / Footprint | Qty | Description & Circuit Role |
| :--- | :--- | :--- | :--- | :--- |
| `U1` | `ESP32-C3 SUPERMINI_TH` | `DIP-16` / 2.54mm TH | 1 | ESP32-C3 RISC-V Wi-Fi MCU module (`GPIO0`, `GPIO1`, `GPIO5`, `GPIO6`, `GPIO7`, `3V3`, `GND`) |
| `U3` | `Hydrostatic / Ultrasonic Water Sensor` | `HDR-1x4` (2.54mm) | 1 | `3.3V` TTL UART water level sensor connector (`1=VCC`, `2=TX`, `3=RX`, `4=GND`) |
| `U4` | `Solar Cell (6V 2W-5W)` | `HDR-1x3` (2.54mm) | 1 | Monocrystalline `6V` (`2W`, `3W`, or `5W`) solar panel input (`1=+` to `Solar+`, `2=NC`, `3=-` to `GND`) |
| `U5` | `18650 3.7V 3000mAh Li-Ion` | `BAT-18650-2P` | 1 | Rechargeable single-cell `18650 3.7V 3000mAh` (`2500mAh–3500mAh`) Li-Ion battery |
| `U6` | `MAX17048G+T10` | `TDFN-8-EP` (2x2mm) | 1 | Micropower 1S Li+ I2C fuel gauge (`0x36`); `CELL`->`P+`, `CTG`/`QSTRT`/`GND`/`EP`->`GND` |
| `U7` | `XC6220B331MR-G` | `SOT-23-5` | 1 | Ultra-low-dropout, low-$I_q$ `3.3V` `1000mA` LDO regulator (alt: `AP2112K-3.3` `600mA` SOT-23-5) |
| `H1` | `CN3791` | `HDR-1x4` (2.54mm) | 1 | CN3791 6V MPPT solar Li-Ion charger stage (`1=Solar+`, `2=Solar-/GND`, `3=BAT-/GND`, `4=BAT+/P+`) |
| `H2` | `1S Li-Ion BMS` | `HDR-1x4` (2.54mm) | 1 | 1S Li-Ion protection board (`1=P+`, `2=P-/GND`, `3=B-`, `4=B+`) |
| `Q1` | `AO3401A` | `SOT-23` | 1 | High-side P-channel MOSFET switching `U3 VCC` (`1=G`, `2=S`->`3V3`, `3=D`->`U3_VCC`; alt `SI2301`, `DMG2305UX`) |
| `SW1` | `Battery Disconnect SW` | `SW-SPST-2P` (2.54mm) | 1 | Physical series slide switch/jumper isolating `P+` from `P+_SW` during USB flashing |
| `D1` | `B220A` | `SMA` (`DO-214AC`) | 1 | Low-$V_F$ `20V 2A` Schottky blocking diode (`Anode=P+_SW`, `Cathode=VIN_LDO`; alt `MBRS320` / `PMEG2020EJ`; upgraded from `SS14` / `MBR0520` per Ngspice `400mA` burst simulation to prevent low-battery brownout) |
| `R1` | `100Ω` | `0805` SMD | 1 | Gate series resistor between `U1.1` (`GPIO5`) and `Q1.1` (`Gate`) |
| `R2` | `100kΩ` | `0805` SMD | 1 | Pull-up resistor from `Q1.1` (`Gate`) to `3V3` keeping `U3` unpowered during deep sleep |
| `R3` | `4.7kΩ` | `0805` SMD | 1 | I2C `SDA` (`GPIO6`) pull-up resistor to `3V3` |
| `R4` | `4.7kΩ` | `0805` SMD | 1 | I2C `SCL` (`GPIO7`) pull-up resistor to `3V3` |
| `R5` | `1kΩ` | `0805` SMD | 1 | RC noise filter series resistor from `P+` to `U6.3` (`VDD`) |
| `R6` | `0.12Ω` | `1206` SMD (1%, 0.5W) | 1 | CN3791 current-sense resistor $R_{CS}$ setting `1000mA` (`1.0A`) charge limit for `18650 3000mAh` cell |
| `C1` | `47µF` | `1206` SMD (`47uF` X5R 10V) | 1 | Primary low-leakage MLCC bulk decoupling capacitor on `3V3` rail to `GND` |
| `C2` | `10µF` | `0805` SMD (`10uF` X5R 10V) | 1 | Secondary MLCC decoupling capacitor on `3V3` rail to `GND` |
| `C3` | `0.1µF` | `0603` SMD (`0.1uF` X7R 16V) | 1 | High-frequency MLCC bypass capacitor near `U1.14` (`3V3`) to `GND` |
| `C4` | `0.1µF` | `0603` SMD (`0.1uF` X7R 16V) | 1 | Fuel gauge `U6.3` (`VDD`) RC filter bypass capacitor to `GND` |
| `C5` | `10µF` | `0805` SMD (`10uF` X5R 10V) | 1 | LDO regulator `U7.1` (`VIN_LDO`) input decoupling capacitor to `GND` |
