# Rooftop & Courtyard Wi-Fi Situation Guide — Default vs. Option A vs. Option C

Because you live on the **1st floor** while your two separate solar water-monitoring modules sit at the **Roof tank** and **Courtyard tank**, use this quick 2-minute smartphone test when you get home to decide whether to use the **Default setup**, **Option A (External Antenna)**, or **Option C (1st-Floor Indoor USB-C Bridge)**.

---

## Step 1: 2-Minute Smartphone Wi-Fi Test When You Get Home

Stand next to the **Roof tank** and then the **Courtyard tank** with your phone connected to your **1st-floor 2.4 GHz Home Wi-Fi** (check the signal strength in `dBm` using any free Wi-Fi Analyzer app):

| Rooftop / Courtyard 2.4 GHz Signal (`RSSI`) | Which Configuration to Use | Hardware Layout to Follow | Firmware to Flash |
| :--- | :--- | :--- | :--- |
| **`-70 dBm` or stronger** (e.g. `-60 dBm`, 3–4 bars) | **Default (Direct Home Wi-Fi)** | [Layout_Updated.jpeg](../Layout_Updated.jpeg) (standard `ESP32-C3 SuperMini` onboard antenna) | Default `pio run -e roof` & `pio run -e courtyard` |
| **`-72 dBm` to `-82 dBm`** (1–2 bars, borderline) | **Option A (External Antenna on `U1`)** | [Layout_Updated.jpeg](../Layout_Updated.jpeg) (`OPTION A` callout box on `U1`: external IPEX dipole or `31 mm` whip wire) | Default `pio run -e roof` & `pio run -e courtyard` (zero code change) |
| **Worse than `-82 dBm` or No Signal** | **Option C (1st-Floor USB-C ESP32-C3 Bridge)** | Tank Nodes: [Layout_Updated.jpeg](../Layout_Updated.jpeg) (`x2`)<br>1st-Floor Bridge: [Layout_OptionC_Bridge.jpeg](../Layout_OptionC_Bridge.jpeg) (`x1`) | Tank Nodes use [OptionCSenderTransport.h](../extras/option_c_bridge/OptionCSenderTransport.h)<br>1st-Floor Bridge runs [bridge_1st_floor_main.cpp](../extras/option_c_bridge/bridge_1st_floor_main.cpp) |

---

## Option A Details: External 2.4 GHz Antenna on `U1` (`+6` to `+10 dB` Signal Boost)

If your 1st-floor Wi-Fi reaches the roof with 1–2 bars (`-72` to `-82 dBm`), the standard `ESP32-C3 SuperMini` ceramic chip antenna may drop packets inside an enclosure, whereas an external antenna connects reliably with **zero firmware or PCB changes**:

1. **Method A1 (Drop-In Board with IPEX/u.FL Connector — Recommended):**
   - Order an **ESP32-C3 SuperMini Plus (IPEX version)** or **Seeed Studio XIAO ESP32C3** (same 16-pin / compact footprint) and snap a `$1` **2.4 GHz IPEX stick-on dipole antenna** onto the inner plastic wall of your weatherproof box (away from the `18650` battery `U5` and metal tank walls).
2. **Method A2 (`31 mm` Quarter-Wave Whip Mod on Standard SuperMini):**
   - If you already have standard `ESP32-C3 SuperMini` boards, carefully desolder the tiny red SMD ceramic antenna block at the top edge and solder a **`31.2 mm` straight length of 22–24 AWG solid insulated copper wire** vertically to the RF feed pad (not the ground pad).

---

## Option C Details: 1st-Floor Indoor USB-C ESP32-C3 Bridge (For Zero Rooftop Wi-Fi)

If the reinforced concrete roof slab completely blocks your 1st-floor Wi-Fi router from reaching the rooftop tank:

### 1. Hardware Layout ([Layout_OptionC_Bridge.jpeg](../Layout_OptionC_Bridge.jpeg) & [schematic_option_c_bridge.json](../hardware/schematic_option_c_bridge.json))
- **Roof & Courtyard Tank Nodes (`x2`):** Build the exact same solar circuit shown in [Layout_Updated.jpeg](../Layout_Updated.jpeg) (one on the Roof, one in the Courtyard).
- **1st-Floor Indoor Bridge (`x1`):** Take a 3rd bare `ESP32-C3 SuperMini` (`U1_BR`), add a `47µF` (`C1_BR`) + `0.1µF` (`C2_BR`) decoupling capacitor across `3V3` and `GND`, and plug its USB-C port into any `5V` phone charger (`J1`) in your **1st-floor room** near your Wi-Fi router (see [Layout_OptionC_Bridge.jpeg](../Layout_OptionC_Bridge.jpeg)).

### 2. Why Option C Works Through Thick Concrete Floors
- The Roof and Courtyard nodes do **not** need to see or associate with your Wi-Fi router.
- Instead, they wake up, read the water sensor (`U3`) and battery fuel gauge (`U6`), and transmit a tiny 28-byte binary frame ([OptionCRadioPacket.h](../extras/option_c_bridge/OptionCRadioPacket.h)) using Espressif's **Long-Range (`WIFI_PROTOCOL_LR`)** 2.4 GHz modulation in **`~30 ms`**.
- That cuts active radio time from `~2.5 seconds` down to `~0.03 seconds` (**5× longer battery autonomy**) and gives far better concrete-slab penetration.

### 3. How to Activate Option C in Firmware
1. Flash [extras/option_c_bridge/bridge_1st_floor_main.cpp](../extras/option_c_bridge/bridge_1st_floor_main.cpp) onto the 1st-floor USB-C `ESP32-C3` and open the Serial Monitor (`115200` baud) to read its printed **MAC Address** and **Wi-Fi Channel**.
2. On the Roof and Courtyard nodes, swap `BlynkTransport` in [src/main.cpp](../src/main.cpp) for `option_c_bridge::OptionCSenderTransport` (from [extras/option_c_bridge/OptionCSenderTransport.h](../extras/option_c_bridge/OptionCSenderTransport.h)) passing the 1st-floor bridge's 6-byte MAC address and channel — `water_core::NodeRunner` handles everything else identically.
