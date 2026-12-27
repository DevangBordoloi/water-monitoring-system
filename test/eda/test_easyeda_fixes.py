"""
Pytest verification suite for M1 EasyEDA Standard v6.x Schematic & PCB deliverables.

Covers:
- Schema, layers, BBOX, unique gId, 22-component inventory & sch<->pcb parity
- All 6 critical circuit fixes independently on schematic and PCB
- 100% schematic-to-PCB netlist equivalence (17 nets + 12 NC pins)
- Computational-geometry PCB DRC (closed BoardOutLine, containment, connectivity,
  copper clearance >= 0.59u, mounting hole clearance, zero courtyard overlaps)
- Adversarial mutation tests proving verify_easyeda.py catches injected defects
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_easyeda as ve  # noqa: E402

SCH_PATH = REPO_ROOT / "hardware" / "schematic_updated.json"
PCB_PATH = REPO_ROOT / "hardware" / "pcb_updated.json"


@pytest.fixture(scope="module")
def sch_data() -> dict:
    assert SCH_PATH.exists(), f"Missing schematic JSON: {SCH_PATH}"
    return json.loads(SCH_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pcb_data() -> dict:
    assert PCB_PATH.exists(), f"Missing PCB JSON: {PCB_PATH}"
    return json.loads(PCB_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def sch_model(sch_data: dict) -> ve.SchematicModel:
    return ve.parse_schematic(sch_data)


@pytest.fixture(scope="module")
def pcb_model(pcb_data: dict) -> ve.PcbModel:
    return ve.parse_pcb(pcb_data)


@pytest.fixture(scope="module")
def sch_nets(sch_model: ve.SchematicModel) -> dict[str, set[tuple[str, str]]]:
    nets, errs = ve.extract_schematic_netlist(sch_model)
    assert errs == [], f"Schematic netlist errors: {errs}"
    return nets


@pytest.fixture(scope="module")
def pcb_nets(pcb_model: ve.PcbModel) -> dict[str, set[tuple[str, str]]]:
    nets, errs = ve.extract_pcb_netlist(pcb_model)
    assert errs == [], f"PCB netlist errors: {errs}"
    return nets


# ---------------------------------------------------------------------------
# Baseline Schema, Inventory & CLI Verification
# ---------------------------------------------------------------------------

def test_cli_verify_easyeda_passes() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "verify_easyeda.py"),
            "--schematic",
            str(SCH_PATH),
            "--pcb",
            str(PCB_PATH),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"CLI failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "PASS:" in proc.stdout


def test_schema_and_layers(sch_model: ve.SchematicModel, pcb_model: ve.PcbModel) -> None:
    errs = ve.verify_schema(sch_model, pcb_model)
    assert errs == []
    assert sch_model.head["docType"] == "1"
    assert pcb_model.head["docType"] == "3"
    assert len(sch_model.canvas_fields) == 15
    assert len(pcb_model.canvas_fields) in (18, 19)
    assert len(sch_model.gids) == len(set(sch_model.gids))
    assert len(pcb_model.gids) == len(set(pcb_model.gids))


def test_22_component_inventory_and_parity(sch_model: ve.SchematicModel, pcb_model: ve.PcbModel) -> None:
    errs = ve.verify_inventory_and_parity(sch_model, pcb_model)
    assert errs == []
    assert len(sch_model.components) == 22
    assert len(pcb_model.components) == 22
    total_sch_pins = sum(len(c.pins) for c in sch_model.components.values())
    total_pcb_pads = sum(len(c.pads) for c in pcb_model.components.values())
    assert total_sch_pins == 76
    assert total_pcb_pads == 76
    for bad in ("U2", "U9", "U10"):
        assert bad not in sch_model.components
        assert bad not in pcb_model.components


# ---------------------------------------------------------------------------
# All 6 Critical Circuit Fixes (Schematic & PCB)
# ---------------------------------------------------------------------------

def test_fix1_solar_polarity(sch_nets: dict, pcb_nets: dict) -> None:
    for nl in (sch_nets, pcb_nets):
        assert ("U4", "1") in nl["SOLAR+"]
        assert ("H1", "1") in nl["SOLAR+"]
        assert ("U4", "3") in nl["GND"]
        assert ("H1", "2") in nl["GND"]
        assert all(("U4", "2") not in pins for pins in nl.values())


def test_fix2_common_ground(sch_nets: dict, pcb_nets: dict) -> None:
    expected_gnd = {
        ("H2", "2"), ("H1", "3"), ("H1", "2"), ("U4", "3"),
        ("U1", "15"), ("U3", "4"), ("U7", "2"),
        ("U6", "1"), ("U6", "4"), ("U6", "6"), ("U6", "9"),
        ("C1", "2"), ("C2", "2"), ("C3", "2"), ("C4", "2"), ("C5", "2"),
    }
    for nl in (sch_nets, pcb_nets):
        assert expected_gnd == nl["GND"]


def test_fix3_max17048_wiring_and_i2c(sch_nets: dict, pcb_nets: dict) -> None:
    for nl in (sch_nets, pcb_nets):
        assert ("U6", "2") in nl["P+"]
        assert {("U6", "1"), ("U6", "4"), ("U6", "6"), ("U6", "9")}.issubset(nl["GND"])
        assert {("R5", "2"), ("C4", "1"), ("U6", "3")} == nl["U6_VDD"]
        assert ("R5", "1") in nl["P+"]
        assert ("C4", "2") in nl["GND"]
        assert {("U1", "2"), ("U6", "8"), ("R3", "1")} == nl["I2C_SDA"]
        assert {("U1", "3"), ("U6", "7"), ("R4", "1")} == nl["I2C_SCL"]
        assert ("R3", "2") in nl["3V3"]
        assert ("R4", "2") in nl["3V3"]
        assert all(("U6", "5") not in pins for pins in nl.values())


def test_fix4_high_side_pmos_and_uart(
    sch_model: ve.SchematicModel, pcb_model: ve.PcbModel, sch_nets: dict, pcb_nets: dict
) -> None:
    assert "AO3401A" in sch_model.components["Q1"].value
    assert "AO3401A" in pcb_model.components["Q1"].value
    for nl in (sch_nets, pcb_nets):
        assert ("Q1", "2") in nl["3V3"]
        assert {("Q1", "3"), ("U3", "1")} == nl["U3_VCC"]
        assert {("U1", "1"), ("R1", "1")} == nl["SENSOR_PWR_EN_N"]
        assert {("R1", "2"), ("R2", "1"), ("Q1", "1")} == nl["Q1_GATE"]
        assert ("R2", "2") in nl["3V3"]
        assert ("U3", "4") in nl["GND"]
        assert {("U1", "9"), ("U3", "3")} == nl["UART_TX_ESP"]
        assert {("U1", "10"), ("U3", "2")} == nl["UART_RX_ESP"]


def test_fix5_isolation_schottky_ldo_mlccs(sch_nets: dict, pcb_nets: dict) -> None:
    for nl in (sch_nets, pcb_nets):
        assert ("SW1", "1") in nl["P+"]
        assert {("SW1", "2"), ("D1", "1")} == nl["P+_SW"]
        assert {("D1", "2"), ("C5", "1"), ("U7", "1"), ("U7", "3")} == nl["VIN_LDO"]
        assert ("U7", "2") in nl["GND"]
        assert ("U7", "5") in nl["3V3"]
        assert {("U7", "5"), ("C1", "1"), ("C2", "1"), ("C3", "1"), ("U1", "14"), ("Q1", "2"), ("R2", "2"), ("R3", "2"), ("R4", "2")} == nl["3V3"]
        assert all(("U1", "16") not in pins for pins in nl.values())
        assert all(("U7", "4") not in pins for pins in nl.values())


def test_fix6_rcs_series_and_battery(
    sch_model: ve.SchematicModel, pcb_model: ve.PcbModel, sch_nets: dict, pcb_nets: dict
) -> None:
    assert sch_model.components["R6"].package == "R1206"
    assert pcb_model.components["R6"].package == "R1206"
    assert "0.12" in sch_model.components["R6"].value
    assert "0.12" in pcb_model.components["R6"].value
    for nl in (sch_nets, pcb_nets):
        assert {("H1", "4"), ("R6", "1")} == nl["CN3791_BAT_OUT"]
        assert ("R6", "2") in nl["P+"]
        assert {("U5", "1"), ("H2", "4")} == nl["B+"]
        assert {("U5", "2"), ("H2", "3")} == nl["B-"]


# ---------------------------------------------------------------------------
# Netlist Equivalence & PCB Computational Geometry DRC
# ---------------------------------------------------------------------------

def test_schematic_to_pcb_netlist_equivalence(sch_nets: dict, pcb_nets: dict) -> None:
    assert len(sch_nets) == 17
    assert ve.verify_netlist_equivalence(sch_nets, pcb_nets) == []


def test_pcb_drc_outline_connectivity_clearances_courtyards(pcb_model: ve.PcbModel) -> None:
    errs = ve.verify_pcb_drc(pcb_model)
    assert errs == [], f"PCB DRC errors: {errs}"


# ---------------------------------------------------------------------------
# Adversarial Mutation Tests (Prove Verifier Catches Every Defect)
# ---------------------------------------------------------------------------

def test_adversarial_mutated_u4_polarity_detected(sch_data: dict, pcb_data: dict) -> None:
    sch_mut = copy.deepcopy(sch_data)
    pcb_mut = copy.deepcopy(pcb_data)
    # Swap U4.1 (+) and U4.3 (-) pad nets on PCB
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("LIB~") and "Solar Cell" in s:
            s = s.replace("~SOLAR+~1~", "~__TMP_GND__~1~")
            s = s.replace("~GND~3~", "~SOLAR+~3~")
            s = s.replace("~__TMP_GND__~1~", "~GND~1~")
            pcb_mut["shape"][i] = s
    res = ve.verify_all(sch_mut, pcb_mut)
    assert not res.ok
    assert any("Fix 1" in e or "mismatch" in e for e in res.errors)


def test_adversarial_broken_gnd_tie_detected(sch_data: dict, pcb_data: dict) -> None:
    sch_mut = copy.deepcopy(sch_data)
    # Remove H2.2 GND wire in schematic (W~380 440 420 440 420 470)
    sch_mut["shape"] = [s for s in sch_mut["shape"] if not s.startswith("W~380 440 420 440")]
    res = ve.verify_all(sch_mut, copy.deepcopy(pcb_data))
    assert not res.ok
    assert any("Floating" in e or "Common GND" in e for e in res.errors)


def test_adversarial_disconnected_pcb_track_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    # Remove the Layer 2 I2C_SDA track connecting U6/R3 to U1.2
    pcb_mut["shape"] = [
        s for s in pcb_mut["shape"]
        if not (s.startswith("TRACK~") and "~2~I2C_SDA~" in s)
    ]
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Unconnected PCB net 'I2C_SDA'" in e for e in res.errors)


def test_adversarial_copper_short_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    # Inject a Layer 1 track carrying 3V3 straight over C1.2 (GND) at (4210, 3038.3)
    pcb_mut["shape"].append("TRACK~2.0~1~3V3~4210 3025.7 4210 3040~gge99999~0")
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Copper clearance violation" in e for e in res.errors)


def test_adversarial_open_board_outline_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    # Break closing edge of BoardOutLine (layer 10)
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("TRACK~1~10~~"):
            pcb_mut["shape"][i] = "TRACK~1~10~~4000 3000 4390 3000 4390 3280 4000 3280~gge1~0"
            break
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("BoardOutLine" in e and "closed loop" in e for e in res.errors)


def test_adversarial_courtyard_overlap_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    # Shift R1 silkscreen box onto R2 silkscreen box (4280..4290, 3121..3139)
    replaced = False
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("LIB~") and "RC0805FR-07100RL" in s:
            new_s = s.replace(
                "4256.0 3125.0 4274.0 3125.0 4274.0 3135.0 4256.0 3135.0 4256.0 3125.0",
                "4278.0 3125.0 4288.0 3125.0 4288.0 3135.0 4278.0 3135.0 4278.0 3125.0",
            )
            assert new_s != s, "Mutation did not match R1 silkscreen coordinates"
            pcb_mut["shape"][i] = new_s
            replaced = True
            break
    assert replaced, "Could not locate R1 LIB~ in PCB"
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("courtyard overlap" in e.lower() for e in res.errors)


def test_adversarial_sch_pcb_net_mismatch_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    pcb_mut["shape"] = [s.replace("U6_VDD", "MAX_VDD") for s in pcb_mut["shape"]]
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Net name mismatch" in e or "MAX_VDD" in e for e in res.errors)


def test_adversarial_duplicate_gid_detected(sch_data: dict, pcb_data: dict) -> None:
    sch_mut = copy.deepcopy(sch_data)
    sch_mut["shape"].append("J~100~100~2.5~#CC0000~gge1~0")
    res = ve.verify_all(sch_mut, copy.deepcopy(pcb_data))
    assert not res.ok
    assert any("Duplicate gIds" in e for e in res.errors)


# ---------------------------------------------------------------------------
# Iteration 2 Hardening Regression & Adversarial Mutation Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("valid_r6", ["0.12Ω", "0.12 Ohm", "0.12R", "120mΩ", "0.120Ω", "0R12"])
def test_r6_exact_value_parser_accepts_equivalent_0_12_ohm(valid_r6: str) -> None:
    parsed = ve.parse_resistance_ohms(valid_r6)
    assert parsed is not None
    assert parsed == pytest.approx(0.12, rel=1e-6)


@pytest.mark.parametrize("bad_r6", ["10.12Ω", "0.12kΩ", "1.2Ω", "10Ω", "0.12uF", ""])
def test_adversarial_r6_wrong_value_detected(sch_data: dict, pcb_data: dict, bad_r6: str) -> None:
    sch_mut = copy.deepcopy(sch_data)
    pcb_mut = copy.deepcopy(pcb_data)
    sch_mut["shape"] = [
        s.replace("name`0.12Ω`", f"name`{bad_r6}`").replace("~0.12Ω~", f"~{bad_r6}~")
        for s in sch_mut["shape"]
    ]
    pcb_mut["shape"] = [
        s.replace("name`0.12Ω`", f"name`{bad_r6}`").replace("~0.12Ω~", f"~{bad_r6}~")
        for s in pcb_mut["shape"]
    ]
    res = ve.verify_all(sch_mut, pcb_mut)
    assert not res.ok
    assert any("R6" in e for e in res.errors)


def test_adversarial_r6_120mohm_equivalent_accepted(sch_data: dict, pcb_data: dict) -> None:
    sch_mut = copy.deepcopy(sch_data)
    pcb_mut = copy.deepcopy(pcb_data)
    sch_mut["shape"] = [
        s.replace("name`0.12Ω`", "name`120mΩ`").replace("~0.12Ω~", "~120mΩ~")
        for s in sch_mut["shape"]
    ]
    pcb_mut["shape"] = [
        s.replace("name`0.12Ω`", "name`120mΩ`").replace("~0.12Ω~", "~120mΩ~")
        for s in pcb_mut["shape"]
    ]
    res = ve.verify_all(sch_mut, pcb_mut)
    assert res.ok, f"Expected 120mΩ to be accepted as 0.12Ω, got errors: {res.errors}"


@pytest.mark.parametrize(
    ("desig", "orig_val", "bad_val"),
    [
        ("R1", "100Ω", "100kΩ"),
        ("R3", "4.7kΩ", "1MΩ"),
        ("R5", "1kΩ", "100kΩ"),
        ("C1", "47µF", "1pF"),
        ("C3", "0.1µF", "10µF"),
        ("U7", "XC6220B331MR-G", "AMS1117-5.0"),
        ("D1", "B220A", "1N4007"),
        ("U6", "MAX17048G+T10", "INA219"),
        ("U1", "ESP32-C3 SUPERMINI_TH", "ATmega328P"),
        ("H1", "CN3791", "TP4056"),
        ("H2", "1S Li-Ion BMS", "LDO_MODULE"),
    ],
)
def test_adversarial_canonical_component_value_and_part_detected(
    sch_data: dict, pcb_data: dict, desig: str, orig_val: str, bad_val: str
) -> None:
    sch_mut = copy.deepcopy(sch_data)
    pcb_mut = copy.deepcopy(pcb_data)
    sch_mut["shape"] = [
        s.replace(f"name`{orig_val}`", f"name`{bad_val}`").replace(f"~{orig_val}~", f"~{bad_val}~")
        if f"~{desig}~" in s else s
        for s in sch_mut["shape"]
    ]
    pcb_mut["shape"] = [
        s.replace(f"name`{orig_val}`", f"name`{bad_val}`").replace(f"~{orig_val}~", f"~{bad_val}~")
        if f"~{desig}~" in s else s
        for s in pcb_mut["shape"]
    ]
    res = ve.verify_all(sch_mut, pcb_mut)
    assert not res.ok
    assert any(desig in e for e in res.errors)


def test_adversarial_floating_same_net_copper_stub_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    pcb_mut["shape"].append("TRACK~2.0~1~3V3~4150.0 3140.0 4160.0 3140.0~gge99920~0")
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Floating copper stub" in e and "3V3" in e for e in res.errors)


def test_adversarial_floating_same_net_via_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    pcb_mut["shape"].append("VIA~4155.0~3140.0~2.4~3V3~0.6~gge99921~0")
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Floating copper stub" in e and "3V3" in e for e in res.errors)


def test_adversarial_orphan_net_track_and_via_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    pcb_mut["shape"].append("TRACK~2.0~1~ORPHAN_NET~4150.0 3140.0 4160.0 3140.0~gge99930~0")
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Orphan copper" in e and "ORPHAN_NET" in e for e in res.errors)

    pcb_mut2 = copy.deepcopy(pcb_data)
    pcb_mut2["shape"].append("VIA~4155.0~3140.0~2.4~ORPHAN_VIA_NET~0.6~gge99931~0")
    res2 = ve.verify_all(copy.deepcopy(sch_data), pcb_mut2)
    assert not res2.ok
    assert any("Orphan copper" in e and "ORPHAN_VIA_NET" in e for e in res2.errors)


def test_adversarial_courtyard_outside_board_outline_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    replaced = False
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("LIB~") and "~U3~" in s:
            new_s = s.replace("4363.0 3118.0 4363.0 3162.0", "4395.0 3118.0 4395.0 3162.0")
            assert new_s != s
            pcb_mut["shape"][i] = new_s
            replaced = True
            break
    assert replaced
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("U3" in e and "BoardOutLine" in e for e in res.errors)


def test_adversarial_concave_outline_track_mid_segment_excursion_detected(
    sch_data: dict, pcb_data: dict
) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    # Indent top edge between x=4065..4080 down to y=3035.
    # All pads, courtyards, and SOLAR+ track endpoints (4050,3025) & (4095,3025) stay inside,
    # while the middle of SOLAR+ track crosses the concave notch.
    replaced = False
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("TRACK~1~10~~"):
            pcb_mut["shape"][i] = (
                "TRACK~1~10~~4000.0 3000.0 4065.0 3000.0 4065.0 3035.0 "
                "4080.0 3035.0 4080.0 3000.0 4390.0 3000.0 4390.0 3280.0 "
                "4000.0 3280.0 4000.0 3000.0~gge1~0"
            )
            replaced = True
            break
    assert replaced
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("TRACK" in e and ("crosses BoardOutLine" in e or "too close to BoardOutLine" in e) for e in res.errors)


def test_adversarial_concave_outline_courtyard_mid_segment_excursion_detected(
    sch_data: dict, pcb_data: dict
) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    # Indent bottom edge between x=4190..4210 up to y=3260.
    # All 4 corners of U5 (4043.5..4346.5, 3182.0..3265.0) stay strictly inside,
    # while U5's bottom courtyard edge crosses the concave notch.
    replaced = False
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("TRACK~1~10~~"):
            pcb_mut["shape"][i] = (
                "TRACK~1~10~~4000.0 3000.0 4390.0 3000.0 4390.0 3280.0 "
                "4210.0 3280.0 4210.0 3260.0 4190.0 3260.0 4190.0 3280.0 "
                "4000.0 3280.0 4000.0 3000.0~gge1~0"
            )
            replaced = True
            break
    assert replaced
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("Component 'U5' courtyard" in e and "BoardOutLine" in e for e in res.errors)


def test_adversarial_flipped_d1_cathode_silkscreen_detected(sch_data: dict, pcb_data: dict) -> None:
    pcb_mut = copy.deepcopy(pcb_data)
    replaced = False
    for i, s in enumerate(pcb_mut["shape"]):
        if s.startswith("LIB~") and "~D1~" in s:
            new_s = s.replace("4173.0 3053.0 4173.0 3067.0", "4167.0 3053.0 4167.0 3067.0")
            assert new_s != s
            pcb_mut["shape"][i] = new_s
            replaced = True
            break
    assert replaced
    res = ve.verify_all(copy.deepcopy(sch_data), pcb_mut)
    assert not res.ok
    assert any("D1" in e and "cathode" in e.lower() for e in res.errors)
