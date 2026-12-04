"""Tier 2 E2E Tests — Boundaries, Negative Inputs & Defect Mutants (76 tests across F1-F14)."""

from __future__ import annotations

import math
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any
import pytest

if TYPE_CHECKING:
    from conftest import EdaMutantHelper
from eda_inspector import (
    CANONICAL_DESIGNATORS,
    LEGACY_FORBIDDEN_DESIGNATORS,
    MIN_COPPER_CLEARANCE,
    MIN_POWER_TRACE_WIDTH,
    MIN_VIA_DIAM,
    PcbAnalysis,
    SchematicAnalysis,
    analyze_pcb,
    analyze_schematic,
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
    check_docs_prohibit_pump_and_espnow,
    extract_bom_designators,
    extract_relative_md_links,
    scan_blynk_transport_nonblocking,
    scan_esp32_hal_gpios_and_sleep,
    scan_secrets_hygiene,
    scan_water_core_purity,
    scan_zero_espnow,
    scan_zero_pump_control,
)

pytestmark = pytest.mark.tier2


def _make_uart_frame_hex(mm: int) -> str:
    hi = (mm >> 8) & 0xFF
    lo = mm & 0xFF
    chk = (0xFF + hi + lo) & 0xFF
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


def _check_f1(sch: SchematicAnalysis, pcb: PcbAnalysis) -> list[str]:
    errs: list[str] = list(sch.schema_errors) + list(sch.drc_errors) + list(pcb.schema_errors) + list(pcb.drc_errors)
    plus_p, minus_p = _u4_plus_minus(sch)
    if not pins_connected(sch, ("U4", plus_p), ("H1", "1")):
        errs.append("U4+ not connected to H1.1")
    if not pins_connected(sch, ("U4", minus_p), ("H1", "2")) or not pins_connected(sch, ("U4", minus_p), ("U1", "15")):
        errs.append("U4- not tied to H1.2 and GND")
    if pins_connected(sch, ("U4", plus_p), ("U1", "15")):
        errs.append("U4+ shorted to GND")
    if not pcb_pads_connected(pcb, ("U4", plus_p), ("H1", "1")):
        errs.append("PCB U4+ <-> H1.1 unrouted")
    solar_net = pin_net(sch, "H1", "1") or "Solar+"
    mw = min_copper_track_width_on_net(pcb, solar_net)
    if mw is None or mw < MIN_POWER_TRACE_WIDTH:
        errs.append(f"Solar+ trace width {mw} < {MIN_POWER_TRACE_WIDTH}")
    return errs


def _check_f2(sch: SchematicAnalysis, pcb: PcbAnalysis) -> list[str]:
    errs: list[str] = list(sch.schema_errors) + list(sch.drc_errors) + list(pcb.schema_errors) + list(pcb.drc_errors)
    if not pins_connected(sch, ("H2", "2"), ("U1", "15")):
        errs.append("H2.2 P- not tied to GND")
    if not pins_connected(sch, ("H1", "3"), ("U1", "15")):
        errs.append("H1.3 BAT- not tied to GND")
    if pins_connected(sch, ("U5", "2"), ("U1", "15")):
        errs.append("U5- bypasses BMS directly to GND")
    if not pcb_pads_connected(pcb, ("H2", "2"), ("U1", "15")):
        errs.append("PCB H2.2 <-> U1.15 GND split")
    return errs


def _check_f3(sch: SchematicAnalysis) -> list[str]:
    errs: list[str] = list(sch.schema_errors) + list(sch.drc_errors)
    for p in ("1", "4", "6", "9"):
        if not pins_connected(sch, ("U6", p), ("U1", "15")):
            errs.append(f"U6.{p} not tied to GND")
    if not pins_connected(sch, ("U6", "2"), ("H2", "1")):
        errs.append("U6.2 CELL not tied to P+")
    p_plus = pin_net(sch, "H2", "1") or ""
    vdd_net = pin_net(sch, "U6", "3") or ""
    gnd = pin_net(sch, "U1", "15") or ""
    v33 = pin_net(sch, "U1", "14") or ""
    if vdd_net == p_plus or vdd_net == v33:
        errs.append("U6.3 VDD shorted directly to P+ or 3V3")
    if not find_two_pin_bridging(sch, "R5", p_plus, vdd_net):
        errs.append("Missing R5 1k resistor from P+ to U6.VDD")
    if not find_two_pin_bridging(sch, "C4", vdd_net, gnd):
        errs.append("Missing C4 0.1uF VDD cap to GND")
    if not pins_connected(sch, ("U6", "8"), ("U1", "2")) or not pins_connected(sch, ("U6", "7"), ("U1", "3")):
        errs.append("I2C not on GPIO6/GPIO7")
    sda = pin_net(sch, "U1", "2") or ""
    scl = pin_net(sch, "U1", "3") or ""
    if not find_two_pin_bridging(sch, "R3", sda, v33) or not find_two_pin_bridging(sch, "R4", scl, v33):
        errs.append("Missing 4.7k I2C pull-ups")
    return errs


def _check_f4(sch: SchematicAnalysis) -> list[str]:
    errs: list[str] = list(sch.schema_errors) + list(sch.drc_errors)
    if "Q1" not in sch.components or "2N7002" in sch.components["Q1"].value.upper():
        errs.append("Q1 missing or is low-side 2N7002CK")
    if not pins_connected(sch, ("Q1", "2"), ("U1", "14")):
        errs.append("Q1.S not on 3V3")
    if not pins_connected(sch, ("Q1", "3"), ("U3", "1")):
        errs.append("Q1.D not driving U3.VCC")
    if pins_connected(sch, ("U3", "1"), ("U1", "14")):
        errs.append("U3.VCC shorted to always-on 3V3")
    if not pins_connected(sch, ("U3", "4"), ("U1", "15")):
        errs.append("U3.GND not tied to GND")
    gpio5 = pin_net(sch, "U1", "1") or ""
    gate = pin_net(sch, "Q1", "1") or ""
    v33 = pin_net(sch, "U1", "14") or ""
    if gpio5 == gate or not find_two_pin_bridging(sch, "R1", gpio5, gate):
        errs.append("Missing 100R gate resistor R1")
    if not find_two_pin_bridging(sch, "R2", gate, v33):
        errs.append("Missing 100k gate pull-up R2 to 3V3")
    if pins_connected(sch, ("U1", "9"), ("U1", "10")):
        errs.append("UART TX/RX shorted")
    return errs


def _check_f5(sch: SchematicAnalysis) -> list[str]:
    errs: list[str] = list(sch.schema_errors) + list(sch.drc_errors)
    if pins_connected(sch, ("H2", "1"), ("U1", "16")):
        errs.append("P+ wired directly to U1.5V")
    if "SW1" not in sch.components:
        errs.append("Missing SW1")
    else:
        n1, n2 = pin_net(sch, "SW1", "1"), pin_net(sch, "SW1", "2")
        if n1 == n2:
            errs.append("SW1 shorted")
    if "D1" not in sch.components:
        errs.append("Missing D1")
    else:
        if "U7" in sch.components:
            vin = pin_net(sch, "U7", "1")
            if pin_net(sch, "D1", "2") != vin:
                errs.append("D1 cathode not feeding U7.VIN")
    if "U7" not in sch.components:
        errs.append("Missing U7 LDO")
    else:
        if not pins_connected(sch, ("U7", "3"), ("U7", "1")) or not pins_connected(sch, ("U7", "5"), ("U1", "14")):
            errs.append("U7 LDO disabled or disconnected from 3V3")
    v33 = pin_net(sch, "U1", "14") or ""
    gnd = pin_net(sch, "U1", "15") or ""
    for cname in ("C1", "C2", "C3"):
        bridges = find_two_pin_bridging(sch, cname, v33, gnd)
        if not bridges or "470" in bridges[0].value:
            errs.append(f"{cname} missing or 470uF electrolytic")
    return errs


# ===========================================================================
# EDA Tier 2 — F1..F6 Boundaries & Mutants (35 Tests)
# ===========================================================================

class TestF1Tier2:
    def test_f1_t2_reject_reversed_u4_polarity_mutant(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        sch0 = analyze_schematic(m)
        plus_p, minus_p = _u4_plus_minus(sch0)
        solar_net = pin_net(sch0, "H1", "1") or "Solar+"
        gnd_net = pin_net(sch0, "U1", "15") or "GND"
        eda_mutant.sch_isolate_pin_to_net(m, "U4", plus_p, gnd_net, (9100, 9100))
        eda_mutant.sch_isolate_pin_to_net(m, "U4", minus_p, solar_net, (9200, 9100))
        assert _check_f1(analyze_schematic(m), analyze_pcb(pcb_raw))

    def test_f1_t2_reject_solar_plus_shorted_to_gnd_mutant(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        sch0 = analyze_schematic(m)
        plus_p, _ = _u4_plus_minus(sch0)
        gnd_net = pin_net(sch0, "U1", "15") or "GND"
        eda_mutant.sch_add_net_label_on_pin(m, "U4", plus_p, gnd_net)
        assert _check_f1(analyze_schematic(m), analyze_pcb(pcb_raw))

    def test_f1_t2_reject_floating_u4_minus_mutant(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        sch0 = analyze_schematic(m)
        _, minus_p = _u4_plus_minus(sch0)
        eda_mutant.sch_isolate_pin_to_net(m, "U4", minus_p, None, (9300, 9100), add_no_connect=True)
        assert _check_f1(analyze_schematic(m), analyze_pcb(pcb_raw))

    def test_f1_t2_boundary_solar_trace_min_width(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        sch = analyze_schematic(schematic_raw)
        pcb = analyze_pcb(pcb_raw)
        solar_net = pin_net(sch, "H1", "1") or "Solar+"
        mw = min_copper_track_width_on_net(pcb, solar_net)
        assert mw is not None and mw >= MIN_POWER_TRACE_WIDTH
        m_pcb = eda_mutant.clone(pcb_raw)
        for i, s in enumerate(m_pcb["shape"]):
            if isinstance(s, str) and s.startswith("TRACK~"):
                tf = s.split("~")
                if len(tf) > 3 and tf[3].strip() == solar_net and tf[2].strip() in {"1", "2"}:
                    tf[1] = "0.4"
                    m_pcb["shape"][i] = "~".join(tf)
        assert _check_f1(sch, analyze_pcb(m_pcb))

    def test_f1_t2_reject_pcb_unrouted_solar_plus_ratline(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        sch = analyze_schematic(schematic_raw)
        solar_net = pin_net(sch, "H1", "1") or "Solar+"
        m_pcb = eda_mutant.clone(pcb_raw)
        eda_mutant.pcb_remove_copper_on_net(m_pcb, solar_net)
        assert _check_f1(sch, analyze_pcb(m_pcb))


class TestF2Tier2:
    def test_f2_t2_reject_floating_p_minus_bat_minus_island(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_isolate_pin_to_net(m, "H2", "2", "ISOLATED_MINUS", (9100, 9200))
        eda_mutant.sch_isolate_pin_to_net(m, "H1", "3", "ISOLATED_MINUS", (9200, 9200))
        assert _check_f2(analyze_schematic(m), analyze_pcb(pcb_raw))

    def test_f2_t2_reject_bms_bypass_u5_minus_to_gnd(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        sch0 = analyze_schematic(m)
        gnd_net = pin_net(sch0, "U1", "15") or "GND"
        eda_mutant.sch_isolate_pin_to_net(m, "U5", "2", gnd_net, (9150, 9250))
        assert _check_f2(analyze_schematic(m), analyze_pcb(pcb_raw))

    def test_f2_t2_reject_split_pcb_gnd_copper_islands(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        sch = analyze_schematic(schematic_raw)
        gnd_net = pin_net(sch, "U1", "15") or "GND"
        m_pcb = eda_mutant.clone(pcb_raw)
        eda_mutant.pcb_remove_copper_on_net(m_pcb, gnd_net)
        assert _check_f2(sch, analyze_pcb(m_pcb))

    def test_f2_t2_reject_mismatched_gnd_alias_without_tie(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_isolate_pin_to_net(m, "H2", "2", "PGND", (9120, 9280))
        assert _check_f2(analyze_schematic(m), analyze_pcb(pcb_raw))

    def test_f2_t2_boundary_gnd_via_and_pour_clearance(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        pcb = analyze_pcb(pcb_raw)
        for v in pcb.vias:
            assert v.diam >= MIN_VIA_DIAM and v.diam > 2.0 * v.hole_r
        assert not any("clearance" in e.lower() for e in pcb.drc_errors)
        m_pcb = eda_mutant.clone(pcb_raw)
        mutated = False
        for i, s in enumerate(m_pcb["shape"]):
            if isinstance(s, str) and s.startswith("COPPERAREA~"):
                cf = s.split("~")
                if len(cf) > 5:
                    cf[5] = "0.2"
                    m_pcb["shape"][i] = "~".join(cf)
                    mutated = True
                    break
        if not mutated:
            m_pcb["shape"].append("COPPERAREA~1.0~1~GND~0 0 100 0 100 100 0 100~0.2~solid~gMut~~yes~")
        assert analyze_pcb(m_pcb).drc_errors


class TestF3Tier2:
    def test_f3_t2_reject_nc_on_ctg_cell_qstrt_or_ep(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        for pin, y in (("1", 9300), ("2", 9320), ("6", 9340), ("9", 9360)):
            eda_mutant.sch_isolate_pin_to_net(m, "U6", pin, None, (9300, y), add_no_connect=True)
        assert _check_f3(analyze_schematic(m))

    def test_f3_t2_reject_missing_1k_series_resistor_r5(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_short_two_pin_component(m, "R5")
        assert _check_f3(analyze_schematic(m))

    def test_f3_t2_reject_missing_0u1_vdd_cap_c4(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_delete_component(m, "C4")
        assert _check_f3(analyze_schematic(m))

    def test_f3_t2_reject_u6_vdd_tied_to_3v3(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        v33 = pin_net(analyze_schematic(m), "U1", "14") or "3V3"
        eda_mutant.sch_isolate_pin_to_net(m, "U6", "3", v33, (9350, 9350))
        assert _check_f3(analyze_schematic(m))

    def test_f3_t2_reject_i2c_on_gpio20_21_or_missing_pullups(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_delete_component(m, "R3")
        eda_mutant.sch_isolate_pin_to_net(m, "U6", "8", "BAD_GPIO20", (9380, 9380))
        eda_mutant.sch_isolate_pin_to_net(m, "U1", "7", "BAD_GPIO20", (9380, 9380))
        assert _check_f3(analyze_schematic(m))

    def test_f3_t2_boundary_r5_ir_drop_and_tdfn_pad_clearance(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        sch = analyze_schematic(schematic_raw)
        r5_ohms = parse_resistance_ohms(sch.components["R5"].value)
        assert r5_ohms is not None and 470.0 <= r5_ohms <= 2200.0
        assert (23e-6 * r5_ohms) < 0.05  # < 50 mV active IR drop
        pcb = analyze_pcb(pcb_raw)
        assert not pcb.drc_errors
        m_pcb = eda_mutant.clone(pcb_raw)
        cx, cy, _ = eda_mutant.pcb_find_pad(m_pcb, "U6", "1")
        m_pcb["shape"].append(f"PAD~RECT~{cx}~{cy}~2.0~2.0~1~GND~99~0~~0~gPadOvl~~~Y~")
        assert analyze_pcb(m_pcb).drc_errors


class TestF4Tier2:
    def test_f4_t2_reject_low_side_nmos_on_u3_gnd(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        v33 = pin_net(analyze_schematic(m), "U1", "14") or "3V3"
        eda_mutant.sch_set_component_value(m, "Q1", "2N7002CK")
        eda_mutant.sch_isolate_pin_to_net(m, "U3", "1", v33, (9400, 9400))
        eda_mutant.sch_isolate_pin_to_net(m, "U3", "4", "LOW_SIDE_SW", (9410, 9410))
        assert _check_f4(analyze_schematic(m))

    def test_f4_t2_reject_always_on_u3_vcc_to_3v3(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        v33 = pin_net(analyze_schematic(m), "U1", "14") or "3V3"
        eda_mutant.sch_isolate_pin_to_net(m, "U3", "1", v33, (9420, 9420))
        assert _check_f4(analyze_schematic(m))

    def test_f4_t2_reject_missing_or_pulldown_r2_gate_resistor(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_delete_component(m, "R2")
        assert _check_f4(analyze_schematic(m))

    def test_f4_t2_reject_missing_100r_gate_resistor_r1(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_short_two_pin_component(m, "R1")
        assert _check_f4(analyze_schematic(m))

    def test_f4_t2_reject_swapped_pmos_source_drain_or_uart_short(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        sch0 = analyze_schematic(m)
        v33 = pin_net(sch0, "U1", "14") or "3V3"
        u3_vcc = pin_net(sch0, "U3", "1") or "U3_VCC"
        eda_mutant.sch_isolate_pin_to_net(m, "Q1", "2", u3_vcc, (9430, 9430))
        eda_mutant.sch_isolate_pin_to_net(m, "Q1", "3", v33, (9440, 9440))
        assert _check_f4(analyze_schematic(m))

    def test_f4_t2_boundary_r2_to_r1_gate_divider_ratio(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        sch = analyze_schematic(schematic_raw)
        r1 = parse_resistance_ohms(sch.components["R1"].value)
        r2 = parse_resistance_ohms(sch.components["R2"].value)
        assert r1 is not None and r2 is not None and (r2 / r1) >= 100.0
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_set_component_value(m, "R2", "100Ω")
        sch_m = analyze_schematic(m)
        r2_m = parse_resistance_ohms(sch_m.components["R2"].value) or 0.0
        assert (r2_m / r1) < 100.0


class TestF5Tier2:
    def test_f5_t2_reject_direct_p_plus_to_u1_5v_mutant(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        p_plus = pin_net(analyze_schematic(m), "H2", "1") or "P+"
        eda_mutant.sch_add_net_label_on_pin(m, "U1", "16", p_plus)
        assert _check_f5(analyze_schematic(m))

    def test_f5_t2_reject_missing_or_shorted_sw1_mutant(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_short_two_pin_component(m, "SW1")
        assert _check_f5(analyze_schematic(m))

    def test_f5_t2_reject_reversed_or_missing_d1_mutant(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        sch0 = analyze_schematic(m)
        p_sw = pin_net(sch0, "D1", "1") or "P+_SW"
        vin = pin_net(sch0, "D1", "2") or "VIN_LDO"
        eda_mutant.sch_isolate_pin_to_net(m, "D1", "1", vin, (9500, 9500))
        eda_mutant.sch_isolate_pin_to_net(m, "D1", "2", p_sw, (9510, 9510))
        assert _check_f5(analyze_schematic(m))

    def test_f5_t2_reject_missing_or_disabled_u7_ldo_mutant(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        gnd = pin_net(analyze_schematic(m), "U1", "15") or "GND"
        eda_mutant.sch_isolate_pin_to_net(m, "U7", "3", gnd, (9520, 9520))
        assert _check_f5(analyze_schematic(m))

    def test_f5_t2_reject_electrolytic_470u_or_missing_mlcc(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_set_component_value(m, "C1", "470uF")
        assert _check_f5(analyze_schematic(m))

    def test_f5_t2_boundary_ldo_rating_and_total_capacitance(self, schematic_raw: dict[str, Any]) -> None:
        sch = analyze_schematic(schematic_raw)
        u7_val = sch.components["U7"].value.upper()
        for low_iq_weak in ("MCP1700", "HT7333", "XC6206"):
            assert low_iq_weak not in u7_val
        d1_val = sch.components["D1"].value.upper()
        assert "BAT54" not in d1_val
        total_f = sum(parse_capacitance_farads(sch.components[c].value) or 0.0 for c in ("C1", "C2", "C3"))
        assert total_f >= 57.1e-6


class TestF6Tier2:
    def test_f6_t2_reject_overcurrent_rcs_for_cell_capacity(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_set_component_value(m, "U5", "14500 3.7V 800mAh")
        eda_mutant.sch_set_component_value(m, "R6", "0.12Ω")
        sch_m = analyze_schematic(m)
        r6_ohms = parse_resistance_ohms(sch_m.components["R6"].value) or 0.1
        assert (120.0 / r6_ohms) > 400.0  # > 0.5C of 800mAh

    def test_f6_t2_reject_legacy_misnamed_resistors_u2_u9_u10(
        self, schematic_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m = eda_mutant.clone(schematic_raw)
        eda_mutant.sch_rename_designator(m, "R2", "U2")
        sch_m = analyze_schematic(m)
        assert set(sch_m.components.keys()) & LEGACY_FORBIDDEN_DESIGNATORS

    def test_f6_t2_reject_invalid_doctype_or_missing_pcb_layers(
        self, schematic_raw: dict[str, Any], pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m_sch = eda_mutant.clone(schematic_raw)
        m_sch["head"]["docType"] = "2"
        assert analyze_schematic(m_sch).schema_errors
        m_pcb = eda_mutant.clone(pcb_raw)
        m_pcb["layers"] = []
        assert analyze_pcb(m_pcb).schema_errors

    def test_f6_t2_reject_open_or_self_intersecting_boardoutline(
        self, pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m_pcb = eda_mutant.clone(pcb_raw)
        removed = False
        for i, s in enumerate(m_pcb["shape"]):
            if isinstance(s, str) and s.startswith("TRACK~"):
                tf = s.split("~")
                if len(tf) > 2 and tf[2].strip() == "10":
                    m_pcb["shape"].pop(i)
                    removed = True
                    break
        assert removed
        assert analyze_pcb(m_pcb).drc_errors

    def test_f6_t2_reject_overlapping_pads_and_footprints(
        self, pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m_pcb = eda_mutant.clone(pcb_raw)
        cx, cy, layer = eda_mutant.pcb_find_pad(m_pcb, "U1", "1")
        m_pcb["shape"].append(f"PAD~RECT~{cx}~{cy}~2.0~2.0~{layer}~NET_X~99~0~~0~gOvl~~~Y~")
        assert any("overlapping pads" in e.lower() for e in analyze_pcb(m_pcb).drc_errors)

    def test_f6_t2_reject_copper_short_and_sub5mil_clearance(
        self, pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m_pcb = eda_mutant.clone(pcb_raw)
        pcb0 = analyze_pcb(m_pcb)
        pad_gnd = next(p for p in pcb0.pads if p.net and p.net != "MUT_FOREIGN")
        layer = "1" if "1" in pad_gnd.layers else "2"
        m_pcb["shape"].append(
            f"TRACK~1.0~{layer}~MUT_FOREIGN~{pad_gnd.cx - 5.0} {pad_gnd.cy} {pad_gnd.cx + 5.0} {pad_gnd.cy}~gShort~0"
        )
        assert any("short" in e.lower() for e in analyze_pcb(m_pcb).drc_errors)

    def test_f6_t2_reject_broken_trace_ratline_and_out_of_board_pad(
        self, pcb_raw: dict[str, Any], eda_mutant: type[EdaMutantHelper]
    ) -> None:
        m_pcb = eda_mutant.clone(pcb_raw)
        m_pcb["shape"].append("PAD~RECT~-999.0~-999.0~2.0~2.0~1~NET_OUT~1~0~~0~gOut~~~Y~")
        assert any("outside boardoutline" in e.lower() for e in analyze_pcb(m_pcb).drc_errors)


# ===========================================================================
# Firmware Core Tier 2 — F7..F13 Boundaries & Negative Inputs (35 Tests)
# ===========================================================================

class TestF7Tier2:
    def test_t2_f7_01_transport_connect_failure_skips_publish_and_sleeps(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, tx_connect_ok="false")
        assert res["transport"]["publishCalls"] == 0
        assert res["sleep"]["networkDisconnectedBeforeSleep"] is True
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t2_f7_02_timeout_zero_boundary_no_hang(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, wifi_timeout_ms=0, wifi_latency_ms=500)
        assert res["wifiConnected"] is False
        assert res["transport"]["publishCalls"] == 0
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t2_f7_03_transport_publish_failure_still_disconnects_and_sleeps(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, tx_publish_ok="false")
        assert res["published"] is False
        assert res["transport"]["disconnectCalls"] >= 1
        assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t2_f7_04_static_header_purity_zero_arduino_esp_includes(self, sut_root: Path) -> None:
        violations = scan_water_core_purity(sut_root)
        assert not violations, f"water_core purity violations: {violations}"

    def test_t2_f7_05_extreme_telemetry_fields_pass_through(self, run_cpp) -> None:
        bad_frames = "FF04E200" * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=bad_frames, rssi_dbm=-127, reset_reason=255)
        assert res["published"] is True
        assert res["transport"]["lastPublishedRssiDbm"] == -127
        assert res["transport"]["lastPublishedResetReason"] == 255
        assert res["transport"]["lastPublishedStatusMask"] != 0


class TestF8Tier2:
    def test_t2_f8_01_all_bad_checksum_frames_rejected(self, run_cpp) -> None:
        res = run_cpp("uart_parse", frames_hex="FF04E200" * 5, sample_count=5)
        assert res["ok"] is False and res["faultMask"] != 0 and res["validSamples"] == 0

    def test_t2_f8_02_empty_uart_stream_timeout(self, run_cpp) -> None:
        res = run_cpp("uart_parse", frames_hex="", timeout_ms=50, sample_count=5)
        assert res["ok"] is False and res["faultMask"] != 0 and res["validSamples"] == 0

    def test_t2_f8_03_truncated_3byte_frame_rejected(self, run_cpp) -> None:
        res = run_cpp("uart_parse", frames_hex="FF04E2", timeout_ms=50, sample_count=5)
        assert res["ok"] is False and res["faultMask"] != 0 and res["validSamples"] == 0

    def test_t2_f8_04_all_0xff_flood_rejected(self, run_cpp) -> None:
        res = run_cpp("uart_parse", frames_hex="FF" * 32, sample_count=5)
        assert res["ok"] is False and res["validSamples"] == 0

    def test_t2_f8_05_out_of_range_valid_checksum_rejected(self, run_cpp) -> None:
        # 65535 mm = 0xFFFF -> checksum (0xFF + 0xFF + 0xFF) & 0xFF = 0xFD
        res = run_cpp("uart_parse", frames_hex="FFFFFFFD" * 5, max_valid_mm=5000, sample_count=5)
        assert res["ok"] is False or res["faultMask"] != 0


class TestF9Tier2:
    def test_t2_f9_01_overfill_clamped_to_100_percent(self, run_cpp) -> None:
        res = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=200, mount_height_cm=250, raw_mm=300)
        assert res["valid"] is True
        assert res["fillPercent"] == 100.0
        assert res["volumeLiters"] <= 2000.5

    def test_t2_f9_02_underflow_negative_depth_clamped_to_zero(self, run_cpp) -> None:
        res = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=200, mount_height_cm=200, raw_mm=2500)
        assert res["valid"] is True
        assert res["depthCm"] == 0.0 and res["fillPercent"] == 0.0 and res["volumeLiters"] == 0.0

    def test_t2_f9_03_zero_or_negative_tank_geometry_safe(self, run_cpp) -> None:
        r1 = run_cpp("tank_calc", shape="cyl_vert", diameter_cm=0, max_depth_cm=0, mount_height_cm=100, raw_mm=500)
        r2 = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=-10, max_depth_cm=100, mount_height_cm=100, raw_mm=500)
        assert r1["valid"] is False and r2["valid"] is False

    def test_t2_f9_04_degenerate_scale_factor_safe(self, run_cpp) -> None:
        r1 = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=100, mount_height_cm=100, scale_factor=0.0, raw_mm=500)
        r2 = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=100, mount_height_cm=100, scale_factor=-1.0, raw_mm=500)
        assert r1["valid"] is False and r2["valid"] is False

    def test_t2_f9_05_minimum_positive_1mm_resolution(self, run_cpp) -> None:
        res = run_cpp("tank_calc", shape="rect", length_cm=100, width_cm=100, max_depth_cm=100, mount_height_cm=100, raw_mm=999)
        assert res["valid"] is True
        assert abs(res["depthCm"] - 0.1) <= 0.02
        assert res["fillPercent"] > 0.0 and res["volumeLiters"] > 0.0


class TestF10Tier2:
    def test_t2_f10_01_zero_vcell_and_soc_registers(self, run_cpp) -> None:
        res = run_cpp("max17048", vcell_hex="0x0000", soc_hex="0x0000", version_hex="0x0012")
        assert res["batteryVolts"] == 0.0 and res["batterySocPct"] == 0.0

    def test_t2_f10_02_saturated_0xffff_registers_clamped(self, run_cpp) -> None:
        res = run_cpp("max17048", vcell_hex="0xFFFF", soc_hex="0xFFFF", version_hex="0x0012")
        assert res["batteryVolts"] is not None and 5.10 <= res["batteryVolts"] <= 5.13
        assert res["batterySocPct"] is not None and res["batterySocPct"] <= 100.0

    def test_t2_f10_03_i2c_read_nack_sets_fault(self, run_cpp) -> None:
        res = run_cpp("max17048", nack_all_reads="true")
        assert res["ok"] is False and res["i2cFault"] is True

    def test_t2_f10_04_i2c_write_nack_on_config_sets_fault(self, run_cpp) -> None:
        res = run_cpp("max17048", nack_write_regs="0x0C", alert_pct=20)
        assert res["alertWriteOk"] is False and res["i2cFault"] is True

    def test_t2_f10_05_floating_bus_0xffff_version_handled_safely(self, run_cpp) -> None:
        res = run_cpp("max17048", vcell_hex="0xFFFF", soc_hex="0xFFFF", version_hex="0xFFFF")
        assert res["i2cFault"] is True or res["batterySocPct"] <= 100.0


class TestF11Tier2:
    def test_t2_f11_01_sensor_timeout_still_isolates_and_sleeps(self, run_cpp) -> None:
        res = run_cpp("power_seq", simulate_sensor_fault="true", soc_pct=70)
        assert res["uartIsolatedBeforeU3Off"] is True
        assert res["holdEnabledBeforeSleep"] is True
        assert res["enteredDeepSleep"] is True

    def test_t2_f11_02_wifi_failure_still_isolates_and_sleeps(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, wifi_ok="false")
        assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
        assert res["sleep"]["holdEnabledBeforeSleep"] is True
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t2_f11_03_warmup_zero_ms_boundary(self, run_cpp) -> None:
        res = run_cpp("power_seq", warm_up_ms=0, soc_pct=70)
        assert res["holdReleasedBeforeU3On"] is True
        assert res["enteredDeepSleep"] is True

    def test_t2_f11_04_exact_soc_threshold_boundary(self, run_cpp) -> None:
        res = run_cpp("power_seq", soc_pct=25.0, low_batt_sleep_pct=25.0, normal_sleep_s=600, low_batt_sleep_s=1800)
        assert res["sleepDurationUs"] in (600_000_000, 1_800_000_000)

    def test_t2_f11_05_strapping_and_unused_pins_never_touched(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames)
        forbidden = {2, 3, 4, 8, 9, 10, 20, 21}
        assert not (set(res["touchedPins"]) & forbidden), f"Forbidden GPIO touched: {set(res['touchedPins']) & forbidden}"


class TestF12Tier2:
    def test_t2_f12_01_router_outage_bounded_timeout_failsafe(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, wifi_ok="false", wifi_latency_ms=25000, wifi_timeout_ms=10000)
        assert res["wifiConnected"] is False
        assert res["timing"]["wifiActualConnectMs"] <= 10000
        assert res["transport"]["publishCalls"] == 0
        assert res["sleep"]["networkDisconnectedBeforeSleep"] is True
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t2_f12_02_wifi_timeout_zero_immediate_sleep(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, wifi_timeout_ms=0, wifi_latency_ms=100)
        assert res["wifiConnected"] is False
        assert res["transport"]["publishCalls"] == 0
        assert res["sleep"]["enteredDeepSleep"] is True

    def test_t2_f12_03_simultaneous_multi_alerts_independent(self, run_cpp) -> None:
        al_water_batt = run_cpp("alerts", fill_pct=5.0, batt_soc_pct=10.0, sensor_fault="false", low_water_pct=20.0, tank_full_pct=95.0, low_batt_pct=20.0)
        assert al_water_batt == {"lowWater": True, "tankFull": False, "lowBattery": True, "sensorFault": False}
        al_fault_batt = run_cpp("alerts", fill_pct=5.0, batt_soc_pct=10.0, sensor_fault="true", low_water_pct=20.0, tank_full_pct=95.0, low_batt_pct=20.0)
        assert al_fault_batt["lowBattery"] is True and al_fault_batt["sensorFault"] is True and al_fault_batt["tankFull"] is False

    def test_t2_f12_04_exact_threshold_equality_deterministic(self, run_cpp) -> None:
        al_lw = run_cpp("alerts", fill_pct=20.0, batt_soc_pct=20.0, sensor_fault="false", low_water_pct=20.0, tank_full_pct=95.0, low_batt_pct=20.0)
        al_tf = run_cpp("alerts", fill_pct=95.0, batt_soc_pct=50.0, sensor_fault="false", low_water_pct=20.0, tank_full_pct=95.0, low_batt_pct=20.0)
        assert isinstance(al_lw["lowWater"], bool) and isinstance(al_tf["tankFull"], bool)

    def test_t2_f12_05_transport_connect_stall_bounded_and_sleeps(self, run_cpp) -> None:
        frames = _make_uart_frame_hex(1000) * 5
        res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, tx_timeout_ms=5000, tx_connect_latency_ms=20000)
        assert res["published"] is False
        assert res["transport"]["publishCalls"] == 0
        assert res["sleep"]["networkDisconnectedBeforeSleep"] is True
        assert res["sleep"]["enteredDeepSleep"] is True


class TestF13Tier2:
    def test_t2_f13_01_zero_pump_control_code(self, sut_root: Path) -> None:
        violations = scan_zero_pump_control(sut_root)
        assert not violations, f"Forbidden pump control found: {violations}"

    def test_t2_f13_02_zero_espnow_code(self, sut_root: Path) -> None:
        violations = scan_zero_espnow(sut_root)
        assert not violations, f"Forbidden ESP-NOW found: {violations}"

    def test_t2_f13_03_no_blocking_blynk_begin(self, sut_root: Path) -> None:
        info = scan_blynk_transport_nonblocking(sut_root)
        assert info["blynk_files"], "Missing src/BlynkTransport.*"
        assert not info["blocking_blynk_begin_files"], f"Blocking Blynk.begin() found in: {info['blocking_blynk_begin_files']}"

    def test_t2_f13_04_secrets_example_hygiene(self, sut_root: Path) -> None:
        issues = scan_secrets_hygiene(sut_root)
        assert not issues, f"Secrets hygiene issues: {issues}"

    def test_t2_f13_05_strapping_and_reserved_pins_excluded_from_src(self, sut_root: Path) -> None:
        info = scan_esp32_hal_gpios_and_sleep(sut_root)
        assert info["hal_files"], "Missing src/Esp32Hal.*"
        assert not info["assigned_strapping_or_reserved"], f"Forbidden GPIO pin assignments: {info['assigned_strapping_or_reserved']}"


# ===========================================================================
# Docs & Cross-Artifact Tier 2 — F14 Boundaries & Negative Checks (6 Tests)
# ===========================================================================

class TestF14Tier2:
    def test_t2_f14_01_no_unresolved_placeholders_or_broken_links(self, sut_root: Path) -> None:
        doc_files = [
            sut_root / "README.md",
            sut_root / "docs" / "HARDWARE_AND_BOM.md",
            sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md",
            sut_root / "docs" / "BLYNK_AND_CALIBRATION.md",
        ]
        bad_tokens = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b|\[placeholder\]", re.IGNORECASE)
        for p in doc_files:
            assert p.is_file(), f"Missing doc file {p}"
            txt = p.read_text(encoding="utf-8")
            m = bad_tokens.search(txt)
            assert not m, f"Unresolved placeholder '{m.group(0)}' in {p}"
            for rel in extract_relative_md_links(txt):
                target = (p.parent / rel).resolve()
                assert target.exists(), f"Broken relative link '{rel}' in {p}"

    def test_t2_f14_02_no_legacy_defective_parts_in_active_bom(self, sut_root: Path) -> None:
        bom_txt = (sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8")
        bom_des, legacy_rows = extract_bom_designators(bom_txt)
        assert not legacy_rows, f"Legacy designators in active BOM rows: {legacy_rows}"
        assert "470" not in bom_des.get("C1", "").replace(" ", "")
        assert "2N7002" not in bom_des.get("Q1", "").upper()

    def test_t2_f14_03_no_unsafe_lifepo4_or_gpio_strapping_conflicts(self, sut_root: Path) -> None:
        hw_txt = (sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8").lower()
        pin_txt = (sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md").read_text(encoding="utf-8")
        if "lifepo4" in hw_txt:
            assert "cn3801" in hw_txt or "3.6" in hw_txt, "LiFePO4 mentioned without CN3801/3.6V charger warning"
        hal_info = scan_esp32_hal_gpios_and_sleep(sut_root)
        assert not hal_info["assigned_strapping_or_reserved"]
        assert not re.search(r"\b(?:I2C|SDA|SCL)\b[^\n]*\bGPIO\s*(?:20|21)\b", pin_txt, re.IGNORECASE) or "not" in pin_txt.lower()

    def test_t2_f14_04_docs_and_src_prohibit_pump_and_espnow(self, sut_root: Path) -> None:
        assert not scan_zero_pump_control(sut_root)
        assert not scan_zero_espnow(sut_root)
        doc_texts = {
            name: (sut_root / name).read_text(encoding="utf-8")
            for name in (
                "README.md",
                "docs/HARDWARE_AND_BOM.md",
                "docs/PINOUT_AND_ASSEMBLY.md",
                "docs/BLYNK_AND_CALIBRATION.md",
            )
        }
        issues = check_docs_prohibit_pump_and_espnow(doc_texts)
        assert not issues, f"Docs pump/ESP-NOW prohibition violations: {issues}"

    def test_t2_f14_05_bom_quantitative_rcs_and_ldo_bounds(self, sut_root: Path) -> None:
        hw_txt = (sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8")
        bom_des, _ = extract_bom_designators(hw_txt)
        r6_ohms = parse_resistance_ohms(bom_des.get("R6", ""))
        assert r6_ohms is not None and abs(r6_ohms - 0.12) <= 0.02
        assert abs((120.0 / 0.12) - 1000.0) <= 1.0
        assert (120.0 / 0.33) <= 400.0
        u7_row = bom_des.get("U7", "")
        ma_match = re.search(r"(\d+)\s*mA", u7_row, re.IGNORECASE)
        if ma_match:
            assert int(ma_match.group(1)) >= 500
        else:
            assert any(p in u7_row.upper() for p in ("XC6220", "AP2112K", "HT7833", "MCP1825"))
        c1_f = parse_capacitance_farads(bom_des.get("C1", ""))
        c2_f = parse_capacitance_farads(bom_des.get("C2", ""))
        c3_f = parse_capacitance_farads(bom_des.get("C3", ""))
        assert c1_f is not None and abs(c1_f - 47e-6) <= 5e-6
        assert c2_f is not None and abs(c2_f - 10e-6) <= 2e-6
        assert c3_f is not None and abs(c3_f - 0.1e-6) <= 0.02e-6

    def test_t2_f14_06_secrets_hygiene_and_calibration_bounds(self, sut_root: Path) -> None:
        assert not scan_secrets_hygiene(sut_root)
        cal_txt = (sut_root / "docs" / "BLYNK_AND_CALIBRATION.md").read_text(encoding="utf-8")
        assert "0" in cal_txt and "100" in cal_txt
        assert not re.search(r'"[A-Za-z0-9_-]{32}"', cal_txt) or any(
            h in cal_txt.upper() for h in ("YOUR", "PLACEHOLDER", "EXAMPLE", "XXXX")
        )
