"""Tier 3 E2E Tests — Cross-Feature Pairwise Combinations (16 tests)."""

from __future__ import annotations

from pathlib import Path
import re
import pytest

from eda_inspector import (
    CANONICAL_DESIGNATORS,
    PcbAnalysis,
    SchematicAnalysis,
    find_two_pin_bridging,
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
    scan_blynk_transport_nonblocking,
    scan_esp32_hal_gpios_and_sleep,
    scan_water_core_purity,
)

pytestmark = pytest.mark.tier3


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
        if "+" in nm:
            plus_pin = p.spice_pin
        elif "-" in nm:
            minus_pin = p.spice_pin
    return plus_pin, minus_pin


def _depth_cm_to_sensor_mm(prof: dict, target_depth_cm: float) -> int:
    if prof.get("mountMode") == "top_down":
        return max(10, int(round((prof["mountHeightCm"] - target_depth_cm) * 10.0)))
    return max(10, int(round((prof.get("mountHeightCm", 0.0) + target_depth_cm) * 10.0)))


def test_t3_01_roof_geometry_alerts_custom_transport(run_cpp) -> None:
    prof = run_cpp("profile_check")["roof"]
    dist_mm = _depth_cm_to_sensor_mm(prof, 0.10 * prof["maxDepthCm"])
    frames = _make_uart_frame_hex(dist_mm) * 5
    res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, vcell_hex="0xCA00", soc_hex="0x5000")
    assert res["published"] is True
    assert res["alerts"]["lowWater"] is True
    assert res["reading"]["fillPercent"] < prof["lowWaterPct"]
    assert res["reading"]["volumeLiters"] > 0.0


def test_t3_02_courtyard_geometry_tank_full_blynk_contract(sut_root: Path, run_cpp) -> None:
    prof = run_cpp("profile_check")["courtyard"]
    dist_mm = _depth_cm_to_sensor_mm(prof, 0.98 * prof["maxDepthCm"])
    res = run_cpp("wake_cycle", profile="courtyard", frames_hex=_make_uart_frame_hex(dist_mm) * 5)
    assert res["alerts"]["tankFull"] is True
    assert 95.0 < res["reading"]["fillPercent"] <= 100.0
    over_mm = _depth_cm_to_sensor_mm(prof, prof["maxDepthCm"] + 20.0)
    res_over = run_cpp("wake_cycle", profile="courtyard", frames_hex=_make_uart_frame_hex(over_mm) * 5)
    assert res_over["reading"]["fillPercent"] <= 100.0
    blynk = scan_blynk_transport_nonblocking(sut_root)
    assert blynk["has_blynk_virtual_write"] and blynk["event_names_present"]["tank_full"]


def test_t3_03_low_battery_plus_sensor_fault_adaptive_sleep(run_cpp) -> None:
    bad_frames = "FF04E200" * 5
    res = run_cpp(
        "wake_cycle",
        profile="roof",
        frames_hex=bad_frames,
        vcell_hex="0xAF00",
        soc_hex="0x0F00",  # 15.0%
        low_batt_pct=20,
        low_batt_sleep_pct=25,
        low_batt_sleep_s=1800,
    )
    assert res["alerts"]["sensorFault"] is True
    assert res["alerts"]["lowBattery"] is True
    assert res["sleep"]["gpio5HighAtSleep"] is True
    assert res["sleep"]["durationUs"] == 1_800_000_000


def test_t3_04_wifi_timeout_plus_low_battery_plus_isolation(run_cpp) -> None:
    frames = _make_uart_frame_hex(1000) * 5
    res = run_cpp(
        "wake_cycle",
        profile="roof",
        frames_hex=frames,
        soc_hex="0x1200",  # 18.0%
        wifi_ok="false",
        wifi_latency_ms=25000,
        wifi_timeout_ms=10000,
        low_batt_sleep_pct=25,
        low_batt_sleep_s=1800,
    )
    assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
    assert res["sleep"]["uartIsolatedBeforeWifiConnect"] is True
    assert res["transport"]["publishCalls"] == 0
    assert res["sleep"]["durationUs"] == 1_800_000_000
    assert res["sleep"]["enteredDeepSleep"] is True


def test_t3_05_uart_median_outlier_plus_tank_calibration(run_cpp) -> None:
    # [850, 9999, 852, 10, 848] -> sorted [10, 848, 850, 852, 9999] -> median 850mm = 85cm
    frames = "".join(_make_uart_frame_hex(v) for v in (850, 9999, 852, 10, 848))
    res = run_cpp(
        "wake_cycle",
        profile="custom",
        shape="rect",
        length_cm=100,
        width_cm=100,
        max_depth_cm=200,
        mount_height_cm=200,
        frames_hex=frames,
    )
    assert abs(res["reading"]["depthCm"] - 115.0) <= 0.2
    assert abs(res["reading"]["volumeLiters"] - 1150.0) <= 2.0


def test_t3_06_max17048_rc_schematic_plus_vcell_driver_hal(
    sut_root: Path, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis, run_cpp
) -> None:
    p_plus = pin_net(sch_analysis, "H2", "1") or ""
    vdd = pin_net(sch_analysis, "U6", "3") or ""
    gnd = pin_net(sch_analysis, "U1", "15") or ""
    assert find_two_pin_bridging(sch_analysis, "R5", p_plus, vdd)
    assert find_two_pin_bridging(sch_analysis, "C4", vdd, gnd)
    assert pins_connected(sch_analysis, ("U6", "2"), ("H2", "1"))
    assert pins_connected(sch_analysis, ("U6", "8"), ("U1", "2"))
    assert pins_connected(sch_analysis, ("U6", "7"), ("U1", "3"))
    assert pcb_pads_connected(pcb_analysis, ("U6", "8"), ("U1", "2"))
    drv = run_cpp("max17048", vcell_hex="0xD200", soc_hex="0x5580", version_hex="0x0012")
    assert abs(drv["batteryVolts"] - 4.200) <= 0.002 and abs(drv["batterySocPct"] - 85.50) <= 0.02
    hal = scan_esp32_hal_gpios_and_sleep(sut_root)
    assert hal["required_pins_referenced"][6] and hal["required_pins_referenced"][7] and hal["has_i2c_0x36"]


def test_t3_07_q1_pmos_schematic_plus_sequencer_isolation_order(
    sut_root: Path, sch_analysis: SchematicAnalysis, run_cpp
) -> None:
    gpio5 = pin_net(sch_analysis, "U1", "1") or ""
    gate = pin_net(sch_analysis, "Q1", "1") or ""
    v33 = pin_net(sch_analysis, "U1", "14") or ""
    assert find_two_pin_bridging(sch_analysis, "R1", gpio5, gate)
    assert find_two_pin_bridging(sch_analysis, "R2", gate, v33)
    assert pins_connected(sch_analysis, ("Q1", "2"), ("U1", "14"))
    assert pins_connected(sch_analysis, ("Q1", "3"), ("U3", "1"))
    assert pins_connected(sch_analysis, ("U3", "4"), ("U1", "15"))
    res = run_cpp("wake_cycle", profile="roof", frames_hex=_make_uart_frame_hex(1000) * 5)
    assert res["sleep"]["holdReleasedBeforeU3On"] is True
    assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
    assert res["sleep"]["holdEnabledBeforeSleep"] is True
    assert scan_esp32_hal_gpios_and_sleep(sut_root)["required_pins_referenced"][5] is True


def test_t3_08_r6_rcs_schematic_plus_bom_plus_18650_spec(
    sut_root: Path, sch_analysis: SchematicAnalysis
) -> None:
    sch_r6 = parse_resistance_ohms(sch_analysis.components["R6"].value)
    bom_txt = (sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8")
    bom_des, _ = extract_bom_designators(bom_txt)
    bom_r6 = parse_resistance_ohms(bom_des.get("R6", ""))
    assert sch_r6 is not None and bom_r6 is not None and abs(sch_r6 - bom_r6) <= 0.01
    i_ch_ma = 120.0 / sch_r6
    assert i_ch_ma <= 1500.0  # <= 0.5C of 3000mAh 18650


def test_t3_09_eda_nets_pcb_pads_esp32hal_pinout_4way(
    sut_root: Path, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
) -> None:
    assert not verify_schematic_pcb_sync(sch_analysis, pcb_analysis)
    hal = scan_esp32_hal_gpios_and_sleep(sut_root)
    pin_txt = (sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md").read_text(encoding="utf-8")
    doc_gpios = extract_pinout_gpios(pin_txt)
    for pin in (0, 1, 5, 6, 7):
        assert hal["required_pins_referenced"][pin] is True
        assert pin in doc_gpios
    assert not hal["assigned_strapping_or_reserved"]
    # NC strapping pins 2/8/9 on U1 (U1.11=GPIO2, U1.4=GPIO8, U1.5=GPIO9) must not be on active I2C/UART/PWR nets
    for u1_nc_pin in ("4", "5", "11"):
        assert not pins_connected(sch_analysis, ("U1", u1_nc_pin), ("U6", "8"))
        assert not pins_connected(sch_analysis, ("U1", u1_nc_pin), ("U3", "1"))


def test_t3_10_isolation_ldo_mlcc_schematic_plus_bom_assembly(
    sut_root: Path, sch_analysis: SchematicAnalysis
) -> None:
    assert pins_connected(sch_analysis, ("U7", "5"), ("U1", "14"))
    assert not pins_connected(sch_analysis, ("H2", "1"), ("U1", "16"))
    bom_txt = (sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8")
    asm_txt = (sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md").read_text(encoding="utf-8").lower()
    bom_des, _ = extract_bom_designators(bom_txt)
    for cap, exp_f in (("C1", 47e-6), ("C2", 10e-6), ("C3", 0.1e-6)):
        sch_f = parse_capacitance_farads(sch_analysis.components[cap].value)
        bom_f = parse_capacitance_farads(bom_des.get(cap, ""))
        assert sch_f and bom_f and abs(sch_f - exp_f) <= exp_f * 0.25 and abs(bom_f - exp_f) <= exp_f * 0.25
    assert "sw1" in asm_txt or "disconnect" in asm_txt


def test_t3_11_solar_polarity_common_ground_plus_pcb_copper(
    sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
) -> None:
    plus_p, minus_p = _u4_plus_minus(sch_analysis)
    assert pins_connected(sch_analysis, ("U4", plus_p), ("H1", "1"))
    assert pcb_pads_connected(pcb_analysis, ("U4", plus_p), ("H1", "1"))
    for comp, pin in (("U4", minus_p), ("H1", "2"), ("H1", "3"), ("H2", "2"), ("U3", "4"), ("U6", "9"), ("U7", "2")):
        assert pins_connected(sch_analysis, (comp, pin), ("U1", "15"))
        assert pcb_pads_connected(pcb_analysis, (comp, pin), ("U1", "15"))
    assert not pcb_analysis.unconnected_nets


def test_t3_12_configurable_uart_protocol_plus_fault_doc(sut_root: Path, run_cpp) -> None:
    r1 = run_cpp("uart_parse", frames_hex=_make_uart_frame_hex(1200) * 5, baud=9600, checksum_mode="sum8")
    r2 = run_cpp("uart_parse", frames_hex=_make_uart_frame_hex(1200, xor_mode=True) * 5, baud=115200, checksum_mode="xor")
    assert r1["ok"] is True and r2["ok"] is True and r2["baudUsed"] == 115200
    r_bad = run_cpp("wake_cycle", profile="roof", frames_hex="FF04E200" * 5)
    assert r_bad["alerts"]["sensorFault"] is True
    cal_doc = (sut_root / "docs" / "BLYNK_AND_CALIBRATION.md").read_text(encoding="utf-8").lower()
    assert "uart" in cal_doc and ("baud" in cal_doc or "protocol" in cal_doc or "sensor_fault" in cal_doc)


def test_t3_13_water_core_isolation_plus_webapp_migration_doc(
    sut_root: Path, purity_probe_result: tuple[int, str]
) -> None:
    assert not scan_water_core_purity(sut_root)
    rc, out = purity_probe_result
    assert rc == 0, f"purity_probe failed:\n{out}"
    doc = (sut_root / "docs" / "BLYNK_AND_CALIBRATION.md").read_text(encoding="utf-8")
    assert "ITelemetryTransport" in doc and "water_core" in doc


def test_t3_14_calibration_math_plus_field_calibration_doc(sut_root: Path, run_cpp) -> None:
    res = run_cpp(
        "tank_calc",
        shape="rect",
        mount_mode="top_down",
        length_cm=100,
        width_cm=100,
        max_depth_cm=200,
        mount_height_cm=200,
        zero_offset_mm=-100,
        scale_factor=1.0,
        raw_mm=1100,
    )
    # Effective distance = 1100mm * 1.0 + (-100mm) = 1000mm = 100cm -> depth = 100cm, 50%
    assert abs(res["depthCm"] - 100.0) <= 0.2
    assert abs(res["fillPercent"] - 50.0) <= 0.2
    doc = (sut_root / "docs" / "BLYNK_AND_CALIBRATION.md").read_text(encoding="utf-8").lower()
    assert any(k in doc for k in ("zero", "offset", "dry", "wet", "scale", "calibrat"))


def test_t3_15_max17048_i2c_nack_plus_telemetry_resilience(run_cpp) -> None:
    frames = _make_uart_frame_hex(900) * 5
    res = run_cpp("wake_cycle", profile="roof", frames_hex=frames, nack_i2c="true")
    assert res["published"] is True
    assert res["reading"]["sensorStatusMask"] != 0
    assert res["reading"]["depthCm"] > 0.0
    assert res["sleep"]["enteredDeepSleep"] is True


def test_t3_16_pcb_silkscreen_bom_table_plus_pio_targets(
    sut_root: Path, pcb_analysis: PcbAnalysis
) -> None:
    ini = parse_platformio_ini(sut_root)
    assert "env:roof" in ini and "env:courtyard" in ini
    readme = (sut_root / "README.md").read_text(encoding="utf-8").lower()
    assert "roof" in readme and "courtyard" in readme
    bom_des, _ = extract_bom_designators((sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8"))
    assert set(pcb_analysis.footprints.keys()) == set(bom_des.keys()) == CANONICAL_DESIGNATORS
