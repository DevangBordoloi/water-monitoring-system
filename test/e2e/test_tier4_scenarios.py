"""Tier 4 E2E Tests — Real-World End-to-End Application Scenarios (7 Scenarios S01-S07)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import pytest

from eda_inspector import (
    CANONICAL_DESIGNATORS,
    PcbAnalysis,
    SchematicAnalysis,
    verify_schematic_pcb_sync,
)
from docs_and_static_inspector import (
    extract_bom_designators,
    extract_pinout_gpios,
    inspect_elf_forbidden_symbols,
    run_pio_build,
    scan_blynk_transport_nonblocking,
    scan_esp32_hal_gpios_and_sleep,
    scan_water_core_purity,
    scan_zero_espnow,
    scan_zero_pump_control,
)

pytestmark = pytest.mark.tier4


def _make_uart_frame_hex(mm: int) -> str:
    hi = (mm >> 8) & 0xFF
    lo = mm & 0xFF
    chk = (0xFF + hi + lo) & 0xFF
    return f"FF{hi:02X}{lo:02X}{chk:02X}"


def _depth_cm_to_sensor_mm(prof: dict, target_depth_cm: float) -> int:
    if prof.get("mountMode") == "top_down":
        return max(10, int(round((prof["mountHeightCm"] - target_depth_cm) * 10.0)))
    return max(10, int(round((prof.get("mountHeightCm", 0.0) + target_depth_cm) * 10.0)))


def test_t4_s01_roof_normal_sunny_cycle(run_cpp) -> None:
    prof = run_cpp("profile_check")["roof"]
    mid_mm = _depth_cm_to_sensor_mm(prof, 0.50 * prof["maxDepthCm"])
    # 4 nominal frames + 1 extreme outlier rejected by 5-sample median filter
    frames = (_make_uart_frame_hex(mid_mm) * 2) + _make_uart_frame_hex(4999) + (_make_uart_frame_hex(mid_mm) * 2)
    res = run_cpp(
        "wake_cycle",
        profile="roof",
        frames_hex=frames,
        vcell_hex="0xCA90",  # ~4.05V
        soc_hex="0x5400",    # 84.0%
        wifi_ok="true",
        wifi_latency_ms=1800,
        rssi_dbm=-68,
    )
    assert res["wifiConnected"] is True
    assert res["published"] is True
    assert res["alerts"] == {"lowWater": False, "tankFull": False, "lowBattery": False, "sensorFault": False}
    assert 45.0 <= res["reading"]["fillPercent"] <= 55.0
    assert res["reading"]["volumeLiters"] > 0.0
    assert abs(res["reading"]["batterySocPct"] - 84.0) <= 0.1
    assert res["reading"]["rssiDbm"] == -68
    assert res["sleep"]["holdReleasedBeforeU3On"] is True
    assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
    assert res["sleep"]["holdEnabledBeforeSleep"] is True
    assert res["sleep"]["durationUs"] == prof["normalSleepSec"] * 1_000_000


def test_t4_s02_courtyard_wifi_router_outage_failsafe(run_cpp) -> None:
    prof = run_cpp("profile_check")["courtyard"]
    mid_mm = _depth_cm_to_sensor_mm(prof, 0.50 * prof["maxDepthCm"])
    res = run_cpp(
        "wake_cycle",
        profile="courtyard",
        frames_hex=_make_uart_frame_hex(mid_mm) * 5,
        wifi_ok="false",
        wifi_latency_ms=30000,
    )
    assert res["wifiConnected"] is False
    assert res["published"] is False
    assert res["transport"]["publishCalls"] == 0
    assert res["timing"]["wifiActualConnectMs"] <= prof["wifiTimeoutMs"]
    assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
    assert res["sleep"]["uartIsolatedBeforeWifiConnect"] is True
    assert res["sleep"]["gpio5HighAtSleep"] is True
    assert res["sleep"]["gpio5HoldAtSleep"] is True
    assert res["sleep"]["globalHoldAtSleep"] is True
    assert res["sleep"]["networkDisconnectedBeforeSleep"] is True
    assert res["sleep"]["enteredDeepSleep"] is True


def test_t4_s03_sensor_disconnected_and_checksum_storm(run_cpp) -> None:
    res_empty = run_cpp("wake_cycle", profile="roof", frames_hex="", vcell_hex="0xCA00", soc_hex="0x5000")
    res_storm = run_cpp("wake_cycle", profile="roof", frames_hex="FF04E200" * 5, vcell_hex="0xCA00", soc_hex="0x5000")
    for res in (res_empty, res_storm):
        assert res["alerts"]["sensorFault"] is True
        assert res["reading"]["sensorStatusMask"] != 0
        assert res["sleep"]["uartIsolatedBeforeU3Off"] is True
        assert res["sleep"]["gpio5HighAtSleep"] is True
        assert res["sleep"]["enteredDeepSleep"] is True


def test_t4_s04_low_battery_adaptive_30min_sleep(run_cpp) -> None:
    prof = run_cpp("profile_check")["roof"]
    mid_mm = _depth_cm_to_sensor_mm(prof, 0.50 * prof["maxDepthCm"])
    # 3.52V -> 3.52 / 78.125e-6 = 45056 = 0xB000; 17.5% -> 17.5 * 256 = 4480 = 0x1180
    res = run_cpp(
        "wake_cycle",
        profile="roof",
        frames_hex=_make_uart_frame_hex(mid_mm) * 5,
        vcell_hex="0xB000",
        soc_hex="0x1180",
    )
    assert res["alerts"]["lowBattery"] is True
    assert abs(res["reading"]["batterySocPct"] - 17.5) <= 0.1
    assert res["published"] is True
    assert res["sleep"]["durationUs"] == prof["lowBattSleepSec"] * 1_000_000


def test_t4_s05_custom_webapp_itelemetrytransport_dropin(custom_webapp_probe_bin: Path) -> None:
    proc = subprocess.run([str(custom_webapp_probe_bin)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"custom_webapp_probe failed:\n{proc.stderr}"
    data = json.loads(proc.stdout.strip())
    for node_key in ("roof", "courtyard"):
        node = data[node_key]
        assert node["published"] is True
        assert node["enteredDeepSleep"] is True
        assert node["payloadCount"] == 1
        payload = node["payload"]
        assert "water.example.com" in payload["endpoint"]
        assert payload["batteryVolts"] > 3.0
        assert payload["batterySocPct"] > 0.0


def test_t4_s06_full_easyeda_manufacturing_and_docs_audit(
    sut_root: Path, sch_analysis: SchematicAnalysis, pcb_analysis: PcbAnalysis
) -> None:
    assert not sch_analysis.schema_errors
    assert not sch_analysis.drc_errors
    assert not pcb_analysis.schema_errors
    assert not pcb_analysis.drc_errors
    assert not pcb_analysis.unconnected_nets
    assert len(pcb_analysis.board_outline_poly) >= 3 and pcb_analysis.board_outline_area > 0.0
    assert not verify_schematic_pcb_sync(sch_analysis, pcb_analysis)

    bom_des, legacy = extract_bom_designators((sut_root / "docs" / "HARDWARE_AND_BOM.md").read_text(encoding="utf-8"))
    assert not legacy
    assert set(sch_analysis.components.keys()) == set(pcb_analysis.footprints.keys()) == set(bom_des.keys()) == CANONICAL_DESIGNATORS

    hal = scan_esp32_hal_gpios_and_sleep(sut_root)
    doc_gpios = extract_pinout_gpios((sut_root / "docs" / "PINOUT_AND_ASSEMBLY.md").read_text(encoding="utf-8"))
    for pin in (0, 1, 5, 6, 7):
        assert hal["required_pins_referenced"][pin] is True
        assert pin in doc_gpios


def test_t4_s07_dual_node_platformio_build_and_prohibition_audit(sut_root: Path) -> None:
    assert not scan_water_core_purity(sut_root)
    assert not scan_zero_pump_control(sut_root)
    assert not scan_zero_espnow(sut_root)
    blynk = scan_blynk_transport_nonblocking(sut_root)
    assert not blynk["blocking_blynk_begin_files"]
    for env in ("roof", "courtyard"):
        rc, out, elf_p, bin_p = run_pio_build(sut_root, env)
        assert rc == 0, f"pio run -e {env} failed:\n{out}"
        assert elf_p.is_file() and elf_p.stat().st_size > 0
        assert bin_p.is_file() and bin_p.stat().st_size > 0
        elf_bad = inspect_elf_forbidden_symbols(elf_p)
        assert not elf_bad, f"Forbidden symbols in {elf_p}: {elf_bad}"
