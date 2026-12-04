"""Tier 1 E2E Tests — Single-Feature Functional Verification (77 tests across F1-F14)."""

from __future__ import annotations

from pathlib import Path
import re
import pytest

from eda_inspector import (
    CANONICAL_DESIGNATORS,
    LEGACY_FORBIDDEN_DESIGNATORS,
    MIN_POWER_TRACE_WIDTH,
    PcbAnalysis,
    SchematicAnalysis,
    find_two_pin_bridging,
    min_copper_track_width_on_net,
    parse_capacitance_farads,
    parse_resistance_ohms,
    pcb_pads_connected,
    pin_net,
    pins_connected,
    verify_schematic_pcb_sync,
)
from docs_and_static_inspector import (
    extract_bom_designators,
    extract_pinout_gpios,
    parse_platformio_ini,
    run_pio_build,
    scan_blynk_transport_nonblocking,
    scan_esp32_hal_gpios_and_sleep,
)

pytestmark = pytest.mark.tier1


def _make_uart_frame_hex(mm: int, xor_mode: bool = False) -> str:
    hi = (mm >> 8) & 0xFF
    lo = mm & 0xFF
    chk = (0xFF ^ hi ^ lo) if xor_mode else ((0xFF + hi + lo) & 0xFF)
    return f"FF{hi:02X}{lo:02X}{chk:02X}"


def _u4_plus_minus(sch: SchematicAnalysis) -> tuple[str, str]:
    u4 = sch.components["U4"]
    plus_pin = "1"
    minus_pin = "3" if any(p.spice_pin == "3" for p in u4.pins) else "2"
    for p in u4.pins:
        nm = p.pin_name.upper()
        if "+" in nm or "POS" in nm:
            plus_pin = p.spice_pin
        elif "-" in nm or "NEG" in nm or "GND" in nm:
            minus_pin = p.spice_pin
    return plus_pin, minus_pin


def _p_plus_net(sch: SchematicAnalysis) -> str | None:
    return pin_net(sch, "H2", "1")


def _solar_plus_net(sch: SchematicAnalysis) -> str | None:
    return pin_net(sch, "H1", "1")


def _gnd_net(sch: SchematicAnalysis) -> str | None:
    return pin_net(sch, "U1", "15")


def _v33_net(sch: SchematicAnalysis) -> str | None:
    return pin_net(sch, "U1", "14")


# ===========================================================================
# EDA Feature F1 — Solar Polarity Fix (R1.1) — 5 Tests
# ===========================================================================

class TestF1SolarPolarity:
    def test_f1_t1_u4_component_present_and_polarized(self, sch_analysis: SchematicAnalysis) -> None:
        assert not sch_analysis.schema_errors, f"Schema errors: {sch_analysis.schema_errors}"
        assert "U4" in sch_analysis.components, "Missing U4 Solar cell in schematic"
        u4 = sch_analysis.components["U4"]
        assert len(u4.pins) >= 2, f"U4 must have >= 2 pins, got {len(u4.pins)}"
        plus_pin, minus_pin = _u4_plus_minus(sch_analysis)
        assert plus_pin != minus_pin

    def test_f1_t1_u4_plus_connected_to_h1_solar_plus(self, sch_analysis: SchematicAnalysis) -> None:
        plus_pin, _ = _u4_plus_minus(sch_analysis)
        assert "H1" in sch_analysis.components
        assert pins_connected(sch_analysis, ("U4", plus_pin), ("H1", "1")), (
            f"U4 (+) must connect to H1.1 (Solar+), nets: U4+={pin_net(sch_analysis, 'U4', plus_pin)}, H1.1={pin_net(sch_analysis, 'H1', '1')}"
        )

    def test_f1_t1_u4_minus_connected_to_h1_solar_minus_and_gnd(self, sch_analysis: SchematicAnalysis) -> None:
        _, minus_pin = _u4_plus_minus(sch_analysis)
        assert pins_connected(sch_analysis, ("U4", minus_pin), ("H1", "2"))
        assert pins_connected(sch_analysis, ("U4", minus_pin), ("U1", "15")), "U4 (-) must tie to system GND"

    def test_f1_t1_u4_polarity_not_inverted(self, sch_analysis: SchematicAnalysis) -> None:
        plus_pin, minus_pin = _u4_plus_minus(sch_analysis)
        assert not pins_connected(sch_analysis, ("U4", plus_pin), ("U1", "15")), "U4 (+) shorted to GND"
        assert not pins_connected(sch_analysis, ("U4", minus_pin), ("H1", "1")), "U4 (-) wired to H1.1 Solar+"

    def test_f1_t1_pcb_solar_plus_and_gnd_routed(
        self, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
    ) -> None:
        plus_pin, minus_pin = _u4_plus_minus(sch_analysis)
        assert pcb_pads_connected(pcb_analysis, ("U4", plus_pin), ("H1", "1")), "PCB U4+ <-> H1.1 not physically connected"
        assert pcb_pads_connected(pcb_analysis, ("U4", minus_pin), ("H1", "2")), "PCB U4- <-> H1.2 not physically connected"
        solar_net = _solar_plus_net(sch_analysis) or "Solar+"
        min_w = min_copper_track_width_on_net(pcb_analysis, solar_net)
        assert min_w is not None and min_w >= MIN_POWER_TRACE_WIDTH, (
            f"Solar+ PCB trace width {min_w} < {MIN_POWER_TRACE_WIDTH} units (15 mil)"
        )


# ===========================================================================
# EDA Feature F2 — Common Ground Fix (R1.2) — 5 Tests
# ===========================================================================

class TestF2CommonGround:
    def test_f2_t1_h2_p_minus_tied_to_gnd(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("H2", "2"), ("U1", "15")), "BMS H2.2 (P-) must tie to system GND"

    def test_f2_t1_h1_bat_minus_tied_to_gnd(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("H1", "3"), ("U1", "15")), "CN3791 H1.3 (BAT-) must tie to system GND"

    def test_f2_t1_single_unified_system_ground(self, sch_analysis: SchematicAnalysis) -> None:
        _, u4_minus = _u4_plus_minus(sch_analysis)
        gnd_pins = [
            ("U1", "15"),
            ("H1", "2"),
            ("H1", "3"),
            ("H2", "2"),
            ("U3", "4"),
            ("U4", u4_minus),
            ("U6", "1"),
            ("U6", "4"),
            ("U6", "6"),
            ("U6", "9"),
            ("U7", "2"),
        ]
        for gp in gnd_pins:
            assert pins_connected(sch_analysis, gp, ("U1", "15")), f"Pin {gp} not tied to unified GND"
        gnd_name = _gnd_net(sch_analysis)
        for cap in ("C1", "C2", "C3", "C4", "C5"):
            c_nets = [pin_net(sch_analysis, cap, p.spice_pin) for p in sch_analysis.components[cap].pins]
            assert gnd_name in c_nets, f"Decoupling cap {cap} missing GND connection"

    def test_f2_t1_battery_b_minus_isolated_via_bms(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("U5", "2"), ("H2", "3")), "U5 (-) must connect to H2.3 (B-)"
        assert not pins_connected(sch_analysis, ("U5", "2"), ("U1", "15")), "U5 (-) must NOT bypass BMS H2 to GND"

    def test_f2_t1_pcb_gnd_single_connected_copper_network(
        self, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
    ) -> None:
        gnd_name = _gnd_net(sch_analysis) or "GND"
        assert gnd_name not in pcb_analysis.unconnected_nets, f"Split PCB GND islands: {pcb_analysis.unconnected_nets.get(gnd_name)}"
        assert pcb_pads_connected(pcb_analysis, ("H2", "2"), ("U1", "15"))
        assert pcb_pads_connected(pcb_analysis, ("H1", "3"), ("U1", "15"))


# ===========================================================================
# EDA Feature F3 — MAX17048 Wiring, RC Filter & I2C (R1.3) — 6 Tests
# ===========================================================================

class TestF3Max17048Wiring:
    def test_f3_t1_u6_ctg_qstrt_ep_gnd_tied_to_gnd(self, sch_analysis: SchematicAnalysis) -> None:
        for pin in ("1", "4", "6", "9"):
            assert pins_connected(sch_analysis, ("U6", pin), ("U1", "15")), f"U6.{pin} must tie to GND"
            assert ("U6", pin) not in sch_analysis.no_connect_pins, f"U6.{pin} must not have O~ no-connect"

    def test_f3_t1_u6_cell_pin2_tied_to_p_plus(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("U6", "2"), ("H2", "1")), "U6.2 (CELL) must tie to P+ (H2.1)"
        assert not pins_connected(sch_analysis, ("U6", "2"), ("U1", "14")), "U6.2 (CELL) must sense P+, not 3V3"

    def test_f3_t1_u6_vdd_1k_rc_filter(self, sch_analysis: SchematicAnalysis) -> None:
        p_plus = _p_plus_net(sch_analysis)
        vdd_net = pin_net(sch_analysis, "U6", "3")
        gnd = _gnd_net(sch_analysis)
        assert p_plus and vdd_net and gnd
        assert p_plus != vdd_net, "U6.3 (VDD) must be fed through R5, not shorted directly to P+"
        assert vdd_net != _v33_net(sch_analysis), "U6.3 (VDD) must come from P+ via R5, not 3V3"
        r5_bridges = find_two_pin_bridging(sch_analysis, "R5", p_plus, vdd_net)
        assert r5_bridges, "R5 must bridge P+ and U6.3 (VDD)"
        r5_ohms = parse_resistance_ohms(r5_bridges[0].value)
        assert r5_ohms is not None and 900.0 <= r5_ohms <= 1100.0, f"R5 expected ~1kΩ, got {r5_bridges[0].value}"
        c4_bridges = find_two_pin_bridging(sch_analysis, "C4", vdd_net, gnd)
        assert c4_bridges, "C4 must decouple U6.3 (VDD) to GND"
        c4_f = parse_capacitance_farads(c4_bridges[0].value)
        assert c4_f is not None and abs(c4_f - 1e-7) <= 2e-8, f"C4 expected 0.1µF, got {c4_bridges[0].value}"

    def test_f3_t1_i2c_on_gpio6_sda_and_gpio7_scl(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("U6", "8"), ("U1", "2")), "U6.8 (SDA) must connect to U1.2 (GPIO6)"
        assert pins_connected(sch_analysis, ("U6", "7"), ("U1", "3")), "U6.7 (SCL) must connect to U1.3 (GPIO7)"
        for nc_pin in ("7", "8"):  # U1.7=GPIO20, U1.8=GPIO21
            assert not pins_connected(sch_analysis, ("U6", "8"), ("U1", nc_pin))
            assert not pins_connected(sch_analysis, ("U6", "7"), ("U1", nc_pin))

    def test_f3_t1_i2c_4k7_pullups_to_3v3(self, sch_analysis: SchematicAnalysis) -> None:
        sda_net = pin_net(sch_analysis, "U1", "2")
        scl_net = pin_net(sch_analysis, "U1", "3")
        v33 = _v33_net(sch_analysis)
        assert sda_net and scl_net and v33 and sda_net != scl_net
        r3_list = find_two_pin_bridging(sch_analysis, "R3", sda_net, v33)
        r4_list = find_two_pin_bridging(sch_analysis, "R4", scl_net, v33)
        assert r3_list, "R3 must pull up I2C_SDA (GPIO6) to 3V3"
        assert r4_list, "R4 must pull up I2C_SCL (GPIO7) to 3V3"
        assert abs((parse_resistance_ohms(r3_list[0].value) or 0) - 4700.0) <= 500.0
        assert abs((parse_resistance_ohms(r4_list[0].value) or 0) - 4700.0) <= 500.0

    def test_f3_t1_pcb_u6_tdfn8_ep_and_i2c_routed(self, pcb_analysis: PcbAnalysis) -> None:
        u6 = pcb_analysis.footprints["U6"]
        assert {str(p.number) for p in u6.pads} >= {"1", "2", "3", "4", "5", "6", "7", "8", "9"}
        assert pcb_pads_connected(pcb_analysis, ("U6", "9"), ("U1", "15"))
        assert pcb_pads_connected(pcb_analysis, ("U6", "8"), ("U1", "2"))
        assert pcb_pads_connected(pcb_analysis, ("U6", "7"), ("U1", "3"))
        assert not pcb_analysis.unconnected_nets


# ===========================================================================
# EDA Feature F4 — High-Side Sensor Switch (R1.4) — 6 Tests
# ===========================================================================

class TestF4HighSideSensorSwitch:
    def test_f4_t1_q1_is_pmos_high_side_on_u3_vcc(self, sch_analysis: SchematicAnalysis) -> None:
        q1 = sch_analysis.components["Q1"]
        val_up = q1.value.upper()
        assert "2N7002" not in val_up, "Q1 must NOT be low-side 2N7002CK"
        assert any(tok in val_up for tok in ("AO3401", "SI2301", "DMG2305", "PMOS", "P-MOS")), (
            f"Q1 must be P-channel MOSFET, got {q1.value}"
        )
        assert pins_connected(sch_analysis, ("Q1", "2"), ("U1", "14")), "Q1.2 (Source) must connect to 3V3"
        assert pins_connected(sch_analysis, ("Q1", "3"), ("U3", "1")), "Q1.3 (Drain) must drive U3.1 (VCC)"
        assert not pins_connected(sch_analysis, ("U3", "1"), ("U1", "14")), "U3.1 (VCC) must be switched, not always-on 3V3"

    def test_f4_t1_u3_gnd_tied_directly_to_system_gnd(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("U3", "4"), ("U1", "15")), "U3.4 (GND) must tie directly to system GND"

    def test_f4_t1_gpio5_drives_q1_gate_via_100r(self, sch_analysis: SchematicAnalysis) -> None:
        gpio5_net = pin_net(sch_analysis, "U1", "1")
        gate_net = pin_net(sch_analysis, "Q1", "1")
        assert gpio5_net and gate_net and gpio5_net != gate_net
        r1_list = find_two_pin_bridging(sch_analysis, "R1", gpio5_net, gate_net)
        assert r1_list, "R1 must connect U1.1 (GPIO5) to Q1.1 (Gate)"
        r1_ohms = parse_resistance_ohms(r1_list[0].value)
        assert r1_ohms is not None and 80.0 <= r1_ohms <= 120.0, f"R1 expected 100Ω, got {r1_list[0].value}"

    def test_f4_t1_gate_pullup_100k_to_3v3(self, sch_analysis: SchematicAnalysis) -> None:
        gate_net = pin_net(sch_analysis, "Q1", "1")
        v33 = _v33_net(sch_analysis)
        assert gate_net and v33
        r2_list = find_two_pin_bridging(sch_analysis, "R2", gate_net, v33)
        assert r2_list, "R2 must pull Q1.1 (Gate) up to 3V3"
        r2_ohms = parse_resistance_ohms(r2_list[0].value)
        assert r2_ohms is not None and 90_000.0 <= r2_ohms <= 110_000.0, f"R2 expected 100kΩ, got {r2_list[0].value}"

    def test_f4_t1_u3_uart_on_gpio0_and_gpio1(self, sch_analysis: SchematicAnalysis) -> None:
        assert pins_connected(sch_analysis, ("U1", "9"), ("U3", "3")), "U1.9 (GPIO0 TX) must connect to U3.3 (RX)"
        assert pins_connected(sch_analysis, ("U1", "10"), ("U3", "2")), "U1.10 (GPIO1 RX) must connect to U3.2 (TX)"
        assert not pins_connected(sch_analysis, ("U1", "9"), ("U1", "10"))

    def test_f4_t1_pcb_q1_sot23_r1_r2_u3_routed(self, pcb_analysis: PcbAnalysis) -> None:
        assert len(pcb_analysis.footprints["Q1"].pads) == 3
        assert len(pcb_analysis.footprints["U3"].pads) >= 4
        assert pcb_pads_connected(pcb_analysis, ("Q1", "2"), ("U1", "14"))
        assert pcb_pads_connected(pcb_analysis, ("Q1", "3"), ("U3", "1"))
        assert pcb_pads_connected(pcb_analysis, ("U3", "4"), ("U1", "15"))
        assert pcb_pads_connected(pcb_analysis, ("U1", "9"), ("U3", "3"))
        assert pcb_pads_connected(pcb_analysis, ("U1", "10"), ("U3", "2"))


# ===========================================================================
# EDA Feature F5 — Isolation, External 3.3V LDO & MLCCs (R1.5) — 6 Tests
# ===========================================================================

class TestF5IsolationAndLdo:
    def test_f5_t1_sw1_series_disconnect_in_p_plus_path(self, sch_analysis: SchematicAnalysis) -> None:
        p_plus = _p_plus_net(sch_analysis)
        sw_pins = sch_analysis.components["SW1"].pins
        sw_nets = [pin_net(sch_analysis, "SW1", p.spice_pin) for p in sw_pins]
        assert p_plus in sw_nets, "SW1 must connect to P+"
        assert len(set(sw_nets)) >= 2, "SW1 pins must not be shorted together"

    def test_f5_t1_d1_schottky_blocks_usb_backfeed(self, sch_analysis: SchematicAnalysis) -> None:
        p_plus = _p_plus_net(sch_analysis)
        sw_nets = [pin_net(sch_analysis, "SW1", p.spice_pin) for p in sch_analysis.components["SW1"].pins]
        p_plus_sw = next((n for n in sw_nets if n != p_plus), None)
        assert p_plus_sw is not None
        assert pin_net(sch_analysis, "D1", "1") == p_plus_sw, "D1 Anode (1) must connect to P+_SW"
        vin_ldo = pin_net(sch_analysis, "U7", "1")
        assert pin_net(sch_analysis, "D1", "2") == vin_ldo, "D1 Cathode (2) must feed VIN_LDO"
        assert p_plus_sw != vin_ldo

    def test_f5_t1_u7_external_3v3_ldo_feeds_u1_3v3(self, sch_analysis: SchematicAnalysis) -> None:
        u7 = sch_analysis.components["U7"]
        assert any(t in u7.value.upper() for t in ("XC6220", "AP2112", "HT7833", "MCP1825")), (
            f"U7 unexpected LDO part: {u7.value}"
        )
        assert pins_connected(sch_analysis, ("U7", "1"), ("U7", "3")), "U7.CE/EN (3) must tie to U7.VIN (1)"
        assert pins_connected(sch_analysis, ("U7", "2"), ("U1", "15")), "U7.GND (2) must tie to GND"
        assert pins_connected(sch_analysis, ("U7", "5"), ("U1", "14")), "U7.VOUT (5) must feed U1.14 (3V3)"

    def test_f5_t1_p_plus_never_wired_to_u1_5v(self, sch_analysis: SchematicAnalysis) -> None:
        assert not pins_connected(sch_analysis, ("H2", "1"), ("U1", "16")), "P+ must NEVER wire directly to U1.16 (5V)"
        assert not pins_connected(sch_analysis, ("SW1", "2"), ("U1", "16")), "P+_SW must NEVER wire directly to U1.16 (5V)"

    def test_f5_t1_mlcc_decoupling_47u_10u_0u1(self, sch_analysis: SchematicAnalysis) -> None:
        v33 = _v33_net(sch_analysis)
        gnd = _gnd_net(sch_analysis)
        vin_ldo = pin_net(sch_analysis, "U7", "1")
        assert v33 and gnd and vin_ldo
        expected_3v3 = {"C1": 47e-6, "C2": 10e-6, "C3": 0.1e-6}
        for cname, exp_f in expected_3v3.items():
            bridges = find_two_pin_bridging(sch_analysis, cname, v33, gnd)
            assert bridges, f"{cname} must decouple 3V3 to GND"
            assert "470" not in bridges[0].value, f"{cname} must not be legacy 470uF electrolytic"
            got_f = parse_capacitance_farads(bridges[0].value)
            assert got_f is not None and abs(got_f - exp_f) <= exp_f * 0.25, f"{cname} expected {exp_f} F, got {bridges[0].value}"
        c5_bridges = find_two_pin_bridging(sch_analysis, "C5", vin_ldo, gnd)
        assert c5_bridges, "C5 must decouple VIN_LDO to GND"

    def test_f5_t1_pcb_power_chain_and_mlccs_routed(
        self, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
    ) -> None:
        assert pcb_pads_connected(pcb_analysis, ("H2", "1"), ("SW1", "1"))
        assert pcb_pads_connected(pcb_analysis, ("SW1", "2"), ("D1", "1"))
        assert pcb_pads_connected(pcb_analysis, ("D1", "2"), ("U7", "1"))
        assert pcb_pads_connected(pcb_analysis, ("U7", "5"), ("U1", "14"))
        v33 = _v33_net(sch_analysis) or "3V3"
        widths = [tr.stroke_width for tr in pcb_analysis.tracks if tr.layer_id in {"1", "2"} and tr.net == v33]
        assert widths, f"No copper tracks found on {v33}"
        assert max(widths) >= MIN_POWER_TRACE_WIDTH and min(widths) >= 1.0, (
            f"3V3 trace widths {widths} violate trunk>={MIN_POWER_TRACE_WIDTH} or branch>=1.0"
        )


# ===========================================================================
# EDA Feature F6 — CN3791 R_CS, Designator Cleanup & Full PCB DRC (R1.6) — 7 Tests
# ===========================================================================

class TestF6ChargeCurrentAndDrc:
    def test_f6_t1_r6_rcs_sized_for_recommended_cell(self, sch_analysis: SchematicAnalysis) -> None:
        assert "R6" in sch_analysis.components, "Missing R6 (R_CS) in schematic"
        r6 = sch_analysis.components["R6"]
        ohms = parse_resistance_ohms(r6.value)
        assert ohms is not None and ohms > 0.0, f"Invalid R6 value: {r6.value}"
        u5_val = sch_analysis.components["U5"].value.upper()
        i_ch_ma = 120.0 / ohms  # I_CH(mA) = 120mV / R_CS(ohms)
        if "14500" in u5_val or "800" in u5_val:
            assert i_ch_ma <= 400.0, f"R6={ohms}Ω gives {i_ch_ma:.0f}mA > 0.5C (400mA) for 800mAh cell"
        else:
            assert 800.0 <= i_ch_ma <= 1500.0, f"R6={ohms}Ω gives {i_ch_ma:.0f}mA outside 18650 3000mAh <=0.5C band"
        p_plus = _p_plus_net(sch_analysis)
        r6_nets = [pin_net(sch_analysis, "R6", p.spice_pin) for p in r6.pins]
        assert p_plus in r6_nets, "R6 must connect to P+/CN3791 charge stage"

    def test_f6_t1_designator_cleanup_and_canonical_bom_set(self, sch_analysis: SchematicAnalysis) -> None:
        sch_set = set(sch_analysis.components.keys())
        assert not (sch_set & LEGACY_FORBIDDEN_DESIGNATORS), f"Legacy designators found: {sch_set & LEGACY_FORBIDDEN_DESIGNATORS}"
        missing = CANONICAL_DESIGNATORS - sch_set
        assert not missing, f"Missing canonical designators: {sorted(missing)}"
        assert len(sch_analysis.all_designators) == len(set(sch_analysis.all_designators)), "Duplicate schematic designators"

    def test_f6_t1_schematic_and_pcb_easyeda_schema_valid(
        self, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
    ) -> None:
        assert not sch_analysis.schema_errors, f"Schematic schema errors: {sch_analysis.schema_errors}"
        assert not sch_analysis.drc_errors, f"Schematic DRC errors: {sch_analysis.drc_errors}"
        assert not pcb_analysis.schema_errors, f"PCB schema errors: {pcb_analysis.schema_errors}"

    def test_f6_t1_schematic_to_pcb_100pct_netlist_sync(
        self, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
    ) -> None:
        sync_errs = verify_schematic_pcb_sync(sch_analysis, pcb_analysis)
        assert not sync_errs, f"Schematic <-> PCB netlist mismatch: {sync_errs}"

    def test_f6_t1_pcb_zero_unconnected_ratlines(self, pcb_analysis: PcbAnalysis) -> None:
        assert not pcb_analysis.unconnected_nets, f"Unconnected PCB nets: {pcb_analysis.unconnected_nets}"

    def test_f6_t1_pcb_zero_shorts_clearance_or_footprint_overlaps(self, pcb_analysis: PcbAnalysis) -> None:
        bad = [
            e for e in pcb_analysis.drc_errors
            if any(k in e.lower() for k in ("short", "clearance", "overlapping pads", "footprint courtyard"))
        ]
        assert not bad, f"PCB copper/overlap DRC errors: {bad}"

    def test_f6_t1_pcb_closed_boardoutline_and_containment(self, pcb_analysis: PcbAnalysis) -> None:
        assert len(pcb_analysis.board_outline_poly) >= 3, "Missing valid closed BoardOutLine polygon"
        assert pcb_analysis.board_outline_area > 0.0
        outline_errs = [
            e for e in pcb_analysis.drc_errors
            if any(k in e.lower() for k in ("boardoutline", "outside", "edge margin"))
        ]
        assert not outline_errs, f"BoardOutLine/containment DRC errors: {outline_errs}"


# ===========================================================================
# Firmware Core Feature F7 — HAL & Transport Abstraction (R2.4) — 5 Tests
# ===========================================================================

class TestF7HalAndTransport:
    def test_t1_f7_01_water_core_purity_standalone_compile(self, purity_probe_result: tuple[int, str]) -> None:
        rc, out = purity_probe_result
        assert rc == 0, f"purity_probe.cpp failed to compile without Arduino/src:\n{out}"

    def test_t1_f7_02_custom_webapp_transport_lifecycle(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(800) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, vcell_hex="0xCA00", soc_hex="0x5000")
        assert res["wifiConnected"] is True
        assert res["published"] is True
        assert res["transport"]["connectCalls"] == 1
        assert res["transport"]["publishCalls"] == 1
        assert res["transport"]["disconnectCalls"] == 1
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t1_f7_03_swap_transport_zero_core_changes(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(950) * 5
        res = run_cpp("swap_transport_check", profile="roof", frames_hex=frames, vcell_hex="0xCA00", soc_hex="0x5000")
        p_rd = res["primary"]["reading"]
        a_rd = res["alternate"]["reading"]
        assert res["primary"]["published"] is True and res["alternate"]["published"] is True
        assert res["primary"]["transport"]["tag"] != res["alternate"]["transport"]["tag"]
        assert abs(p_rd["depthCm"] - a_rd["depthCm"]) < 1e-3
        assert abs(p_rd["fillPercent"] - a_rd["fillPercent"]) < 1e-3
        assert abs(p_rd["batteryVolts"] - a_rd["batteryVolts"]) < 1e-3

    def test_t1_f7_04_sequential_roof_and_courtyard_no_bleed(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(750) * 5
        r1 = run_cpp("wake_cycle", profile="roof", frames_hex=frames, vcell_hex="0xCA00", soc_hex="0x5000")
        r2 = run_cpp("wake_cycle", profile="courtyard", frames_hex=frames, vcell_hex="0xCA00", soc_hex="0x5000")
        assert r1["nodeId"] != r2["nodeId"]
        assert r1["published"] is True and r2["published"] is True

    def test_t1_f7_05_node_profiles_compile_and_populate(self, run_cpp) -> None:
        res = run_cpp("profile_check")
        roof = res["roof"]
        cy = res["courtyard"]
        assert roof["nodeId"] and cy["nodeId"] and roof["nodeId"] != cy["nodeId"]
        assert roof["sensorPowerPin"] == 5 and cy["sensorPowerPin"] == 5
        assert roof["i2cSdaPin"] == 6 and roof["i2cSclPin"] == 7
        assert roof["uartTxPin"] == 0 and roof["uartRxPin"] == 1
        assert roof["max17048Addr"] == 0x36 and cy["max17048Addr"] == 0x36
        assert roof["maxDepthCm"] > 0 and cy["maxDepthCm"] > 0


# ===========================================================================
# Firmware Core Feature F8 — U3 UART Parser & Median Filter (R2.1) — 5 Tests
# ===========================================================================

class TestF8UartParser:
    def test_t1_f8_01_five_identical_valid_frames(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1250) * 5
        res = run_cpp("uart_parse", frames_hex=frames, sample_count=5)
        assert res["ok"] is True
        assert res["faultMask"] == 0
        assert res["validSamples"] == 5
        assert abs(res["medianMm"] - 1250.0) <= 0.1

    def test_t1_f8_02_median_filter_rejects_high_spike(self, run_cpp) -> None:
        frames = "".join(_make_uart_frame_hex(v) for v in (1000, 1005, 4500, 1002, 1004))
        res = run_cpp("uart_parse", frames_hex=frames, sample_count=5)
        assert res["ok"] is True
        assert 1000.0 <= res["medianMm"] <= 1005.0, f"Outlier 4500mm polluted median: {res['medianMm']}"

    def test_t1_f8_03_resync_over_leading_noise_bytes(self, run_cpp) -> None:
        frames = "1234" + _make_uart_frame_hex(1100) + "56" + _make_uart_frame_hex(1100) * 4
        res = run_cpp("uart_parse", frames_hex=frames, sample_count=5)
        assert res["ok"] is True
        assert abs(res["medianMm"] - 1100.0) <= 0.1

    def test_t1_f8_04_configurable_baud_and_xor_checksum(self, run_cpp) -> None:
        frames = "".join(_make_uart_frame_hex(900, xor_mode=True) for _ in range(5))
        res = run_cpp("uart_parse", frames_hex=frames, baud=115200, checksum_mode="xor", sample_count=5)
        assert res["ok"] is True
        assert res["baudUsed"] == 115200
        assert abs(res["medianMm"] - 900.0) <= 0.1

    def test_t1_f8_05_single_bad_checksum_ignored_among_five_valid(self, run_cpp) -> None:
        bad = "FF04E200"  # wrong checksum
        good = _make_uart_frame_hex(1250)
        res = run_cpp("uart_parse", frames_hex=good + bad + good * 4, sample_count=5)
        assert res["ok"] is True
        assert res["validSamples"] == 5
        assert abs(res["medianMm"] - 1250.0) <= 0.1


# ===========================================================================
# Firmware Core Feature F9 — Tank Calibration Math (R2.1) — 5 Tests
# ===========================================================================

class TestF9TankCalibration:
    def test_t1_f9_01_vertical_cylinder_mid_fill(self, run_cpp) -> None:
        # Sensor mounts at 200cm, distance=1000mm (100cm) -> depth=100cm, r=50cm -> pi*2500*100/1000 = 785.398 L
        res = run_cpp(
            "tank_calc",
            shape="cyl_vert",
            diameter_cm=100,
            max_depth_cm=200,
            mount_height_cm=200,
            raw_mm=1000,
        )
        assert res["valid"] is True
        assert abs(res["depthCm"] - 100.0) <= 0.1
        assert abs(res["fillPercent"] - 50.0) <= 0.1
        assert abs(res["volumeLiters"] - 785.398) <= 0.5

    def test_t1_f9_02_rectangular_tank_mid_fill(self, run_cpp) -> None:
        res = run_cpp(
            "tank_calc",
            shape="rect",
            length_cm=200,
            width_cm=100,
            max_depth_cm=150,
            mount_height_cm=150,
            raw_mm=750,
        )
        assert res["valid"] is True
        assert abs(res["depthCm"] - 75.0) <= 0.1
        assert abs(res["fillPercent"] - 50.0) <= 0.1
        assert abs(res["volumeLiters"] - 1500.0) <= 0.2

    def test_t1_f9_03_empty_tank_zero_depth(self, run_cpp) -> None:
        res = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=100, mount_height_cm=100, raw_mm=1000)
        assert res["valid"] is True
        assert res["depthCm"] == 0.0
        assert res["fillPercent"] == 0.0
        assert res["volumeLiters"] == 0.0

    def test_t1_f9_04_full_tank_100_percent(self, run_cpp) -> None:
        res = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=100, mount_height_cm=120, raw_mm=200)
        assert res["valid"] is True
        assert abs(res["depthCm"] - 100.0) <= 0.1
        assert abs(res["fillPercent"] - 100.0) <= 0.1
        assert abs(res["volumeLiters"] - 1000.0) <= 0.5

    def test_t1_f9_05_zero_offset_and_scale_factor(self, run_cpp) -> None:
        base = run_cpp(
            "tank_calc",
            shape="rect",
            mount_mode="top_down",
            length_cm=100,
            width_cm=100,
            max_depth_cm=200,
            mount_height_cm=200,
            zero_offset_mm=0,
            scale_factor=1.0,
            raw_mm=1000,
        )
        cal = run_cpp(
            "tank_calc",
            shape="rect",
            mount_mode="top_down",
            length_cm=100,
            width_cm=100,
            max_depth_cm=200,
            mount_height_cm=200,
            zero_offset_mm=50,
            scale_factor=1.02,
            raw_mm=1000,
        )
        assert base["valid"] is True and cal["valid"] is True
        assert abs(cal["depthCm"] - base["depthCm"]) >= 1.0
        assert 0.0 < cal["fillPercent"] < 100.0 and cal["volumeLiters"] > 0.0


# ===========================================================================
# Firmware Core Feature F10 — MAX17048 I2C Driver (R2.2) — 5 Tests
# ===========================================================================

class TestF10Max17048Driver:
    def test_t1_f10_01_vcell_nominal_4v2(self, run_cpp) -> None:
        res = run_cpp("max17048", vcell_hex="0xD200", soc_hex="0x6400", version_hex="0x0012")
        assert res["ok"] is True and res["i2cFault"] is False
        assert res["addrUsed"] == 0x36
        assert abs(res["batteryVolts"] - 4.200) <= 0.002

    def test_t1_f10_02_soc_fractional_read(self, run_cpp) -> None:
        res = run_cpp("max17048", vcell_hex="0xC800", soc_hex="0x5580", version_hex="0x0012")
        assert res["ok"] is True
        assert abs(res["batterySocPct"] - 85.50) <= 0.02

    def test_t1_f10_03_vcell_and_soc_discharge_point(self, run_cpp) -> None:
        res = run_cpp("max17048", vcell_hex="0xBA00", soc_hex="0x0F40", version_hex="0x0012")
        assert res["ok"] is True
        assert abs(res["batteryVolts"] - 3.720) <= 0.002
        assert abs(res["batterySocPct"] - 15.25) <= 0.02

    def test_t1_f10_04_version_probe_valid_id(self, run_cpp) -> None:
        res = run_cpp("max17048", version_hex="0x0012")
        assert res["ok"] is True and res["i2cFault"] is False
        assert res["version"] == 0x0012

    def test_t1_f10_05_config_athd_write_preserves_upper_bits(self, run_cpp) -> None:
        res = run_cpp("max17048", config_hex="0x971C", alert_pct=20)
        assert res["alertWriteOk"] is True
        assert res["writtenConfigHex"] == "0x970C"  # 32 - 20 = 12 = 0x0C


# ===========================================================================
# Firmware Core Feature F11 — Power Sequencer & UART Pin Isolation (R2.1) — 5 Tests
# ===========================================================================

class TestF11PowerSequencer:
    def test_t1_f11_01_wake_hold_release_before_u3_on(self, run_cpp) -> None:
        res = run_cpp("power_seq", warm_up_ms=300, soc_pct=70)
        assert res["holdReleasedBeforeU3On"] is True

    def test_t1_f11_02_u3_power_on_warmup_then_uart_begin(self, run_cpp) -> None:
        res = run_cpp("power_seq", warm_up_ms=350, soc_pct=70)
        evs = res["events"]
        idx_on = next(i for i, e in enumerate(evs) if e["actor"] == "gpio" and e["op"] in ("write", "configureOutput") and e["arg1"] == 5 and e["arg2"] == 0)
        idx_delay = next(i for i, e in enumerate(evs) if e["actor"] == "clock" and e["op"] == "delayMs" and e["arg1"] >= 350)
        idx_uart = next(i for i, e in enumerate(evs) if e["actor"] == "uart" and e["op"] == "begin")
        assert idx_on < idx_delay and idx_uart < idx_delay

    def test_t1_f11_03_pre_sleep_uart_isolation_before_u3_off(self, run_cpp) -> None:
        res = run_cpp("power_seq", warm_up_ms=300, soc_pct=70)
        assert res["uartIsolatedBeforeU3Off"] is True

    def test_t1_f11_04_deep_sleep_gpio5_hold_lock_before_sleep(self, run_cpp) -> None:
        res = run_cpp("power_seq", warm_up_ms=300, soc_pct=70)
        assert res["holdEnabledBeforeSleep"] is True
        assert res["enteredDeepSleep"] is True

    def test_t1_f11_05_adaptive_sleep_normal_vs_low_battery(self, run_cpp) -> None:
        norm = run_cpp("power_seq", soc_pct=70, low_batt_sleep_pct=25, normal_sleep_s=600, low_batt_sleep_s=1800)
        low = run_cpp("power_seq", soc_pct=15, low_batt_sleep_pct=25, normal_sleep_s=600, low_batt_sleep_s=1800)
        assert norm["sleepDurationUs"] == 600_000_000
        assert low["sleepDurationUs"] == 1_800_000_000


# ===========================================================================
# Firmware Core Feature F12 — Alert Thresholds & Bounded Wi-Fi State Machine (R2.3) — 5 Tests
# ===========================================================================

class TestF12AlertsAndBoundedWifi:
    def test_t1_f12_01_nominal_wake_cycle_no_alerts(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, vcell_hex="0xCA00", soc_hex="0x5000")
        al = res["alerts"]
        assert al == {"lowWater": False, "tankFull": False, "lowBattery": False, "sensorFault": False}
        assert res["published"] is True
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t1_f12_02_low_water_alert(self, run_cpp) -> None:
        al = run_cpp("alerts", fill_pct=15.0, batt_soc_pct=80.0, sensor_fault="false", low_water_pct=20.0, tank_full_pct=95.0, low_batt_pct=20.0)
        assert al == {"lowWater": True, "tankFull": False, "lowBattery": False, "sensorFault": False}

    def test_t1_f12_03_tank_full_alert(self, run_cpp) -> None:
        al = run_cpp("alerts", fill_pct=97.0, batt_soc_pct=80.0, sensor_fault="false", low_water_pct=20.0, tank_full_pct=95.0, low_batt_pct=20.0)
        assert al == {"lowWater": False, "tankFull": True, "lowBattery": False, "sensorFault": False}

    def test_t1_f12_04_low_battery_alert_and_extended_sleep(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, vcell_hex="0xAF00", soc_hex="0x0C00", low_batt_pct=20, low_batt_sleep_pct=25, low_batt_sleep_s=1800)
        assert res["alerts"]["lowBattery"] is True
        assert res["published"] is True
        assert res["sleep"]["durationUs"] == 1_800_000_000

    def test_t1_f12_05_sensor_fault_propagation_while_wifi_online(self, run_cpp) -> None:
        bad = "FF04E200" * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=bad, vcell_hex="0xCA00", soc_hex="0x5000")
        assert res["alerts"]["sensorFault"] is True
        assert res["reading"]["sensorStatusMask"] != 0
        assert res["published"] is True
        assert res["sleep"]["enteredDeepSleep"] is True


# ===========================================================================
# Firmware Target Feature F13 — PlatformIO ESP32-C3 Target & Blynk Adapter (R2) — 5 Tests
# ===========================================================================

class TestF13PlatformIoAndBlynkTarget:
    def test_t1_f13_01_platformio_ini_roof_and_courtyard_envs(self, sut_root: Path) -> None:
        cfg = parse_platformio_ini(sut_root)
        for env in ("env:roof", "env:courtyard"):
            assert env in cfg, f"Missing [{env}] in platformio.ini"
            sec = cfg[env]
            assert "esp32-c3" in sec.get("board", "").lower()
            assert "espressif32" in sec.get("platform", "").lower()
            assert "arduino" in sec.get("framework", "").lower()
            assert "blynk" in sec.get("lib_deps", "").lower()
            flags = sec.get("build_flags", "")
            assert "ARDUINO_USB_CDC_ON_BOOT=1" in flags
            assert "ARDUINO_USB_MODE=1" in flags
        assert "NODE_ROOF" in cfg["env:roof"].get("build_flags", "")
        assert "NODE_COURTYARD" in cfg["env:courtyard"].get("build_flags", "")

    def test_t1_f13_02_pio_build_roof_firmware(self, sut_root: Path) -> None:
        rc, out, elf_p, bin_p = run_pio_build(sut_root, "roof")
        assert rc == 0, f"pio run -e roof failed:\n{out}"
        assert elf_p.is_file() and elf_p.stat().st_size > 0
        assert bin_p.is_file() and bin_p.stat().st_size > 0

    def test_t1_f13_03_pio_build_courtyard_firmware(self, sut_root: Path) -> None:
        rc, out, elf_p, bin_p = run_pio_build(sut_root, "courtyard")
        assert rc == 0, f"pio run -e courtyard failed:\n{out}"
        assert elf_p.is_file() and elf_p.stat().st_size > 0
        assert bin_p.is_file() and bin_p.stat().st_size > 0

    def test_t1_f13_04_esp32_hal_gpios_and_sleep_hold_apis(self, sut_root: Path) -> None:
        info = scan_esp32_hal_gpios_and_sleep(sut_root)
        assert info["hal_files"], "Missing src/Esp32Hal.*"
        assert all(info["required_pins_referenced"].values()), f"Missing canonical GPIO pins: {info['required_pins_referenced']}"
        assert info["has_gpio_hold_en"] and info["has_gpio_hold_dis"]
        assert info["has_deep_sleep_hold_en"] and info["has_deep_sleep_hold_dis"]
        assert info["has_esp_deep_sleep_start"]
        assert info["has_wifi_begin"] and info["has_wifi_disconnect_or_off"] and info["has_bounded_timeout_loop"]
        assert info["has_i2c_0x36"]

    def test_t1_f13_05_blynk_transport_nonblocking_implementation(self, sut_root: Path) -> None:
        info = scan_blynk_transport_nonblocking(sut_root)
        assert info["blynk_files"], "Missing src/BlynkTransport.*"
        assert not info["blocking_blynk_begin_files"], f"Blocking Blynk.begin() forbidden: {info['blocking_blynk_begin_files']}"
        assert info["inherits_itelemetry"]
        assert info["has_blynk_config"] and info["has_blynk_connect"]
        assert info["has_blynk_virtual_write"] and info["has_blynk_log_event"]
        assert all(info["event_names_present"].values()), f"Missing Blynk event names: {info['event_names_present']}"


# ===========================================================================
# Docs & Cross-Artifact Feature F14 — Hardware Recs, BOM & Setup Docs (R3) — 7 Tests
# ===========================================================================

class TestF14DocsAndCrossArtifact:
    def test_t1_f14_01_docs_exist_and_readme_quickstart(self, sut_root: Path) -> None:
        paths = [
            sut_root / "README.md",
            sut_root / "docs" / "HARDWARE_AND_BOM.md",
            sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md",
            sut_root / "docs" / "BLYNK_AND_CALIBRATION.md",
        ]
        for p in paths:
            assert p.is_file() and p.stat().st_size > 300, f"Missing or too small doc file: {p}"
        readme = paths[0].read_text(encoding="utf-8").lower()
        for kw in ("roof", "courtyard", "esp32-c3", "blynk", "wi-fi", "hardware", "lib/water_core", "src", "docs", "pio run", "cmake", "pytest"):
            assert kw in readme or kw.replace("-", "") in readme.replace("-", ""), f"README.md missing '{kw}'"

    def test_t1_f14_02_battery_solar_thermal_and_rcs_math(self, sut_root: Path) -> None:
        p = sut_root / "docs" / "HARDWARE_AND_BOM.md"
        assert p.is_file(), f"Missing {p}"
        txt = p.read_text(encoding="utf-8")
        low = txt.lower()
        assert "18650" in low and ("3000" in low or "2500" in low)
        assert "lifepo4" in low and "cn3801" in low and "3.6" in low
        assert "14500" in low and "0.33" in low
        assert "6v" in low and any(w in low for w in ("2w", "3w", "5w"))
        assert "120" in low and ("r_cs" in low or "rcs" in low) and "0.12" in low
        assert any(t in low for t in ("55", "60", "65")) and "45" in low and "shad" in low

    def test_t1_f14_03_complete_bom_all_22_designators(self, sut_root: Path) -> None:
        p = sut_root / "docs" / "HARDWARE_AND_BOM.md"
        assert p.is_file(), f"Missing {p}"
        txt = p.read_text(encoding="utf-8")
        bom, _ = extract_bom_designators(txt)
        missing = CANONICAL_DESIGNATORS - set(bom.keys())
        assert not missing, f"BOM missing canonical designators: {sorted(missing)}"
        norm = txt.replace("µ", "u").replace("μ", "u").lower()
        for tok in ("esp32-c3", "uart", "solar", "18650", "max17048", "cn3791", "bms", "100k", "4.7k", "0.12", "47uf", "10uf", "0.1uf"):
            assert tok in norm, f"HARDWARE_AND_BOM.md missing key part/value token '{tok}'"
        assert any(t in norm for t in ("xc6220", "ap2112k"))
        assert any(t in norm for t in ("ao3401", "si2301", "dmg2305"))
        assert any(t in norm for t in ("ss14", "mbr0520"))

    def test_t1_f14_04_pinout_strapping_and_eptfe_assembly(self, sut_root: Path) -> None:
        p = sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md"
        assert p.is_file(), f"Missing {p}"
        txt = p.read_text(encoding="utf-8")
        low = txt.lower()
        gpios = extract_pinout_gpios(txt)
        for pin in (0, 1, 5, 6, 7):
            assert pin in gpios, f"PINOUT_AND_ASSEMBLY.md pinout table missing GPIO{pin}"
        for strap in ("gpio2", "gpio8", "gpio9", "gpio20", "gpio21"):
            assert strap in low or strap.replace("gpio", "gpio ") in low, f"Missing strapping/unused note for {strap}"
        assert "eptfe" in low or "gore" in low
        assert "75" in low and "dbm" in low
        assert "sw1" in low or "disconnect" in low

    def test_t1_f14_05_blynk_datastreams_events_calibration(self, sut_root: Path) -> None:
        p = sut_root / "docs" / "BLYNK_AND_CALIBRATION.md"
        assert p.is_file(), f"Missing {p}"
        low = p.read_text(encoding="utf-8").lower()
        for kw in ("roof", "courtyard", "depth", "liter", "soc", "rssi", "low_water", "tank_full", "low_battery", "sensor_fault", "calibrat"):
            assert kw in low, f"BLYNK_AND_CALIBRATION.md missing '{kw}'"

    def test_t1_f14_06_custom_webapp_migration_guide(self, sut_root: Path) -> None:
        p = sut_root / "docs" / "BLYNK_AND_CALIBRATION.md"
        assert p.is_file(), f"Missing {p}"
        txt = p.read_text(encoding="utf-8")
        for kw in ("ITelemetryTransport", "connect", "publish", "disconnect", "TelemetryReading", "AlertFlags", "water_core"):
            assert kw in txt, f"BLYNK_AND_CALIBRATION.md migration guide missing '{kw}'"

    def test_t1_f14_07_cross_artifact_designators_and_gpios(
        self,
        sut_root: Path,
        sch_analysis: SchematicAnalysis,
        pcb_analysis: PcbAnalysis,
    ) -> None:
        bom_txt = (sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8")
        pin_txt = (sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md").read_text(encoding="utf-8")
        bom_des, _ = extract_bom_designators(bom_txt)
        sch_des = set(sch_analysis.components.keys())
        pcb_des = set(pcb_analysis.footprints.keys())
        assert sch_des == pcb_des == set(bom_des.keys()) == CANONICAL_DESIGNATORS, (
            f"4-way designator mismatch: sch={sorted(sch_des)}, pcb={sorted(pcb_des)}, bom={sorted(bom_des.keys())}"
        )
        hal_info = scan_esp32_hal_gpios_and_sleep(sut_root)
        doc_gpios = extract_pinout_gpios(pin_txt)
        for pin in (0, 1, 5, 6, 7):
            assert hal_info["required_pins_referenced"][pin] is True
            assert pin in doc_gpios
        assert hal_info["has_i2c_0x36"] is True
        assert "0x36" in pin_txt.lower() or "0x36" in bom_txt.lower()
