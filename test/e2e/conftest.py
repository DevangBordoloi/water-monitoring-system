"""Pytest configuration, --tier CLI filtering, WATER_E2E_ROOT contract, and E2E fixtures."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Callable
import pytest

SUITE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SUITE_DIR.parent.parent
CPP_HARNESS_SRC_DIR = SUITE_DIR / "cpp_harness"

if str(SUITE_DIR) not in sys.path:
    sys.path.insert(0, str(SUITE_DIR))

from eda_inspector import (
    SchematicAnalysis,
    PcbAnalysis,
    analyze_pcb,
    analyze_schematic,
    load_json_file,
)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--tier",
        action="store",
        default="all",
        help="Run specific E2E tier(s): 'all', '1', '2', '3', '4', or comma-separated like '1,2'.",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "tier1: Tier 1 single-feature happy-path E2E tests")
    config.addinivalue_line("markers", "tier2: Tier 2 boundary, negative, and mutant E2E tests")
    config.addinivalue_line("markers", "tier3: Tier 3 cross-feature pairwise combination E2E tests")
    config.addinivalue_line("markers", "tier4: Tier 4 real-world application scenario E2E tests")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    raw = str(config.getoption("--tier") or "all").strip().lower()
    if raw == "all":
        return
    tokens = [t.strip() for t in raw.split(",") if t.strip()]
    valid = {"1", "2", "3", "4"}
    bad = [t for t in tokens if t not in valid]
    if not tokens or bad:
        raise pytest.UsageError(f"Invalid --tier value '{raw}'. Expected 'all' or comma-separated subset of 1,2,3,4.")
    wanted_markers = {f"tier{t}" for t in tokens}
    selected: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        item_markers = {m.name for m in item.iter_markers()}
        if item_markers & wanted_markers:
            selected.append(item)
        else:
            deselected.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


def resolve_sut_root() -> Path:
    env_val = os.environ.get("WATER_E2E_ROOT", "").strip()
    if env_val:
        return Path(env_val).resolve()
    return REPO_ROOT


@pytest.fixture(scope="session")
def sut_root() -> Path:
    """System-Under-Test root directory (defaults strictly to REPO_ROOT; NO fallback)."""
    root = resolve_sut_root()
    if not root.exists():
        pytest.fail(f"SUT_ROOT does not exist: {root}")
    return root


# ---------------------------------------------------------------------------
# EDA Fixtures & Position-Independent Mutant Helpers
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def schematic_path(sut_root: Path) -> Path:
    p = sut_root / "hardware" / "schematic_updated.json"
    if not p.is_file():
        pytest.fail(f"Missing required EDA schematic deliverable: {p}")
    return p


@pytest.fixture(scope="session")
def pcb_path(sut_root: Path) -> Path:
    p = sut_root / "hardware" / "pcb_updated.json"
    if not p.is_file():
        pytest.fail(f"Missing required EDA PCB deliverable: {p}")
    return p


@pytest.fixture(scope="session")
def schematic_raw(schematic_path: Path) -> dict[str, Any]:
    try:
        data = load_json_file(schematic_path)
    except Exception as exc:
        pytest.fail(f"Failed to parse schematic JSON {schematic_path}: {exc}")
    if not isinstance(data, dict):
        pytest.fail(f"Schematic JSON root must be dict: {schematic_path}")
    return data


@pytest.fixture(scope="session")
def pcb_raw(pcb_path: Path) -> dict[str, Any]:
    try:
        data = load_json_file(pcb_path)
    except Exception as exc:
        pytest.fail(f"Failed to parse PCB JSON {pcb_path}: {exc}")
    if not isinstance(data, dict):
        pytest.fail(f"PCB JSON root must be dict: {pcb_path}")
    return data


@pytest.fixture(scope="session")
def sch_analysis(schematic_raw: dict[str, Any]) -> SchematicAnalysis:
    return analyze_schematic(schematic_raw)


@pytest.fixture(scope="session")
def pcb_analysis(pcb_raw: dict[str, Any]) -> PcbAnalysis:
    return analyze_pcb(pcb_raw)


class EdaMutantHelper:
    """Position-independent EasyEDA Standard schematic & PCB mutation helpers for Tier 2 tests."""

    @staticmethod
    def clone(doc: dict[str, Any]) -> dict[str, Any]:
        return copy.deepcopy(doc)

    @staticmethod
    def _t_text_idx(tf: list[str]) -> int:
        if len(tf) >= 13 and tf[11].strip().lower() == "comment":
            return 12
        return 11

    @classmethod
    def _find_sch_lib_idx(cls, doc: dict[str, Any], designator: str) -> int:
        for idx, s in enumerate(doc.get("shape", [])):
            if not isinstance(s, str) or not s.startswith("LIB~"):
                continue
            for chunk in s.split("#@$")[1:]:
                if chunk.startswith("T~P~"):
                    tf = chunk.split("~")
                    t_idx = cls._t_text_idx(tf)
                    if len(tf) > t_idx and tf[t_idx].strip() == designator:
                        return idx
        raise AssertionError(f"Schematic LIB~ designator '{designator}' not found for mutation")

    @classmethod
    def sch_get_pin_dot(cls, doc: dict[str, Any], designator: str, spice_pin: str) -> tuple[float, float]:
        idx = cls._find_sch_lib_idx(doc, designator)
        entry = doc["shape"][idx]
        for chunk in entry.split("#@$")[1:]:
            if chunk.startswith("P~"):
                segs = chunk.split("^^")
                hdr = segs[0].split("~")
                if len(hdr) >= 4 and hdr[3].strip() == str(spice_pin):
                    dot = segs[1].split("~")
                    return float(dot[0]), float(dot[1])
        raise AssertionError(f"Pin {designator}.{spice_pin} not found in schematic")

    @classmethod
    def sch_isolate_pin_to_net(
        cls,
        doc: dict[str, Any],
        designator: str,
        spice_pin: str,
        new_net: str | None,
        new_xy: tuple[float, float],
        add_no_connect: bool = False,
    ) -> None:
        """Move a pin's hotspot to new_xy (detaching old wire/labels) and optionally bind to new_net or O~."""
        idx = cls._find_sch_lib_idx(doc, designator)
        chunks = doc["shape"][idx].split("#@$")
        replaced = False
        for c_i in range(1, len(chunks)):
            ch = chunks[c_i]
            if ch.startswith("P~"):
                segs = ch.split("^^")
                hdr = segs[0].split("~")
                if len(hdr) >= 4 and hdr[3].strip() == str(spice_pin):
                    segs[1] = f"{new_xy[0]}~{new_xy[1]}"
                    chunks[c_i] = "^^".join(segs)
                    replaced = True
                    break
        if not replaced:
            raise AssertionError(f"Could not relocate pin {designator}.{spice_pin}")
        doc["shape"][idx] = "#@$".join(chunks)
        if new_net:
            doc["shape"].append(f"N~{new_xy[0]}~{new_xy[1]}~0~#0000FF~{new_net}~mutN_{designator}_{spice_pin}~")
        if add_no_connect:
            doc["shape"].append(f"O~{new_xy[0]}~{new_xy[1]}~mutO_{designator}_{spice_pin}~M 0 0~#0000FF")

    @classmethod
    def sch_add_net_label_on_pin(cls, doc: dict[str, Any], designator: str, spice_pin: str, net_name: str) -> None:
        x, y = cls.sch_get_pin_dot(doc, designator, spice_pin)
        doc["shape"].append(f"N~{x}~{y}~0~#0000FF~{net_name}~mutShort_{designator}_{spice_pin}~")

    @classmethod
    def sch_set_component_value(cls, doc: dict[str, Any], designator: str, new_value: str) -> None:
        idx = cls._find_sch_lib_idx(doc, designator)
        chunks = doc["shape"][idx].split("#@$")
        for c_i in range(1, len(chunks)):
            if chunks[c_i].startswith("T~N~"):
                tf = chunks[c_i].split("~")
                t_idx = cls._t_text_idx(tf)
                if len(tf) > t_idx:
                    tf[t_idx] = new_value
                    chunks[c_i] = "~".join(tf)
        doc["shape"][idx] = "#@$".join(chunks)

    @classmethod
    def sch_rename_designator(cls, doc: dict[str, Any], old_des: str, new_des: str) -> None:
        idx = cls._find_sch_lib_idx(doc, old_des)
        chunks = doc["shape"][idx].split("#@$")
        for c_i in range(1, len(chunks)):
            if chunks[c_i].startswith("T~P~"):
                tf = chunks[c_i].split("~")
                t_idx = cls._t_text_idx(tf)
                if len(tf) > t_idx and tf[t_idx].strip() == old_des:
                    tf[t_idx] = new_des
                    chunks[c_i] = "~".join(tf)
        doc["shape"][idx] = "#@$".join(chunks)

    @classmethod
    def sch_delete_component(cls, doc: dict[str, Any], designator: str) -> None:
        idx = cls._find_sch_lib_idx(doc, designator)
        doc["shape"].pop(idx)

    @classmethod
    def sch_short_two_pin_component(cls, doc: dict[str, Any], designator: str) -> None:
        """Delete a 2-pin series component and short its two pins' nets via a wire."""
        p1 = cls.sch_get_pin_dot(doc, designator, "1")
        p2 = cls.sch_get_pin_dot(doc, designator, "2")
        cls.sch_delete_component(doc, designator)
        doc["shape"].append(f"W~{p1[0]} {p1[1]} {p2[0]} {p2[1]}~#008800~1~0~none~mutBridge~0")

    @staticmethod
    def pcb_remove_copper_on_net(doc: dict[str, Any], net_name: str) -> None:
        new_shapes: list[str] = []
        for s in doc.get("shape", []):
            if not isinstance(s, str):
                continue
            if s.startswith("TRACK~"):
                tf = s.split("~")
                if len(tf) > 3 and tf[2].strip() in {"1", "2"} and tf[3].strip() == net_name:
                    continue
            elif s.startswith("VIA~"):
                vf = s.split("~")
                if len(vf) > 4 and vf[4].strip() == net_name:
                    continue
            elif s.startswith("COPPERAREA~"):
                cf = s.split("~")
                if len(cf) > 3 and cf[3].strip() == net_name:
                    continue
            elif s.startswith("SOLIDREGION~"):
                sf = s.split("~")
                if len(sf) > 2 and sf[2].strip() == net_name:
                    continue
            new_shapes.append(s)
        doc["shape"] = new_shapes

    @staticmethod
    def pcb_find_pad(doc: dict[str, Any], designator: str, pad_num: str) -> tuple[float, float, str]:
        for s in doc.get("shape", []):
            if not isinstance(s, str) or not s.startswith("LIB~"):
                continue
            chunks = s.split("#@$")
            is_target = False
            for ch in chunks[1:]:
                if ch.startswith("TEXT~P~"):
                    tf = ch.split("~")
                    if len(tf) >= 11 and tf[10].strip() == designator:
                        is_target = True
                        break
            if is_target:
                for ch in chunks[1:]:
                    if ch.startswith("PAD~"):
                        pf = ch.split("~")
                        if len(pf) >= 9 and pf[8].strip() == str(pad_num):
                            return float(pf[2]), float(pf[3]), pf[6].strip()
        raise AssertionError(f"PCB pad {designator}.{pad_num} not found")


@pytest.fixture(scope="session")
def eda_mutant() -> type[EdaMutantHelper]:
    return EdaMutantHelper


# ---------------------------------------------------------------------------
# MSVC / CMake Toolchain & Standalone C++ E2E Harness Fixtures
# ---------------------------------------------------------------------------

def _locate_vs_tools() -> tuple[Path, Path]:
    vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
    vs_path: Path | None = None
    if vswhere.is_file():
        res = subprocess.run(
            [str(vswhere), "-latest", "-property", "installationPath"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0 and res.stdout.strip():
            cand = Path(res.stdout.strip().splitlines()[0])
            if cand.exists():
                vs_path = cand
    if vs_path is None:
        fallback = Path(r"C:\Program Files\Microsoft Visual Studio\18\Community")
        if fallback.exists():
            vs_path = fallback
    if vs_path is None:
        pytest.fail("Visual Studio installation not found (vswhere.exe and fallback both failed)")

    vcvars = vs_path / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    cmake_exe = vs_path / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "CMake" / "bin" / "cmake.exe"
    if not vcvars.is_file():
        pytest.fail(f"vcvars64.bat not found at {vcvars}")
    if not cmake_exe.is_file():
        which_cmake = shutil.which("cmake")
        if which_cmake:
            cmake_exe = Path(which_cmake)
        else:
            pytest.fail(f"cmake.exe not found at {cmake_exe}")
    return vcvars, cmake_exe


def _run_in_vcvars(vcvars: Path, cmd: str, work_dir: Path, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    bat_path = work_dir / "_e2e_vcvars_exec.bat"
    bat_path.write_text(
        f'@echo off\r\ncall "{vcvars}" >nul\r\nif errorlevel 1 exit /b %errorlevel%\r\n{cmd}\r\n',
        encoding="utf-8",
    )
    return subprocess.run(
        ["cmd", "/d", "/c", str(bat_path)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


@pytest.fixture(scope="session")
def vs_tools() -> tuple[Path, Path]:
    return _locate_vs_tools()


@pytest.fixture(scope="session")
def cpp_build_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("e2e_cpp_build")


@pytest.fixture(scope="session")
def _cmake_configured(sut_root: Path, cpp_build_dir: Path, vs_tools: tuple[Path, Path]) -> Path:
    wc_inc = sut_root / "lib" / "water_core" / "include" / "water_core"
    wc_src = sut_root / "lib" / "water_core" / "src"
    node_prof = sut_root / "src" / "node_profiles.h"
    missing = [str(p) for p in (wc_inc, wc_src, node_prof) if not p.exists()]
    if missing:
        pytest.fail(f"Missing required C++ firmware deliverables under SUT_ROOT={sut_root}: {missing}")

    vcvars, cmake_exe = vs_tools
    ninja_exe = cmake_exe.parent.parent.parent / "Ninja" / "ninja.exe"
    gen_args = f'-G Ninja -DCMAKE_MAKE_PROGRAM="{ninja_exe}"' if ninja_exe.is_file() else '-G "NMake Makefiles"'
    cfg_cmd = (
        f'"{cmake_exe}" -S "{CPP_HARNESS_SRC_DIR.as_posix()}" -B "{cpp_build_dir.as_posix()}" '
        f'{gen_args} -DCMAKE_CXX_COMPILER=cl.exe -DWATER_SUT_ROOT="{sut_root.as_posix()}"'
    )
    res = _run_in_vcvars(vcvars, cfg_cmd, cpp_build_dir)
    if res.returncode != 0:
        pytest.fail(f"CMake configure failed for C++ E2E harness:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return cpp_build_dir


@pytest.fixture(scope="session")
def cpp_harness_bin(_cmake_configured: Path, vs_tools: tuple[Path, Path]) -> Path:
    vcvars, cmake_exe = vs_tools
    res = _run_in_vcvars(
        vcvars,
        f'"{cmake_exe}" --build "{_cmake_configured}" --target water_e2e_harness',
        _cmake_configured,
        timeout=180,
    )
    if res.returncode != 0:
        pytest.fail(f"Failed to compile water_e2e_harness:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    exe = _cmake_configured / "water_e2e_harness.exe"
    if not exe.is_file():
        pytest.fail(f"Built executable missing at {exe}")
    return exe


@pytest.fixture(scope="session")
def purity_probe_result(sut_root: Path, cpp_build_dir: Path, vs_tools: tuple[Path, Path]) -> tuple[int, str]:
    """Compile purity_probe.cpp with ONLY -I <SUT_ROOT>/lib/water_core/include (zero src/ or Arduino paths)."""
    wc_inc = sut_root / "lib" / "water_core" / "include"
    if not wc_inc.is_dir():
        pytest.fail(f"Missing water_core include directory: {wc_inc}")
    vcvars, _ = vs_tools
    obj_out = cpp_build_dir / "purity_probe_standalone.obj"
    probe_cpp = CPP_HARNESS_SRC_DIR / "purity_probe.cpp"
    cmd = f'cl.exe /nologo /std:c++17 /EHsc /W4 /c /I "{wc_inc}" "{probe_cpp}" /Fo:"{obj_out}"'
    res = _run_in_vcvars(vcvars, cmd, cpp_build_dir)
    return res.returncode, (res.stdout or "") + "\n" + (res.stderr or "")


@pytest.fixture(scope="session")
def custom_webapp_probe_bin(_cmake_configured: Path, vs_tools: tuple[Path, Path]) -> Path:
    vcvars, cmake_exe = vs_tools
    res = _run_in_vcvars(
        vcvars,
        f'"{cmake_exe}" --build "{_cmake_configured}" --target custom_webapp_probe',
        _cmake_configured,
        timeout=180,
    )
    if res.returncode != 0:
        pytest.fail(f"Failed to compile custom_webapp_probe:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    exe = _cmake_configured / "custom_webapp_probe.exe"
    if not exe.is_file():
        pytest.fail(f"Built custom_webapp_probe missing at {exe}")
    return exe


@pytest.fixture(scope="session")
def run_cpp(cpp_harness_bin: Path) -> Callable[..., dict[str, Any]]:
    def _runner(mode: str, **kv: Any) -> dict[str, Any]:
        kv_str = ";".join(f"{k}={v}" for k, v in kv.items())
        args = [str(cpp_harness_bin), "--mode", mode]
        if kv_str:
            args.extend(["--kv", kv_str])
        res = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            pytest.fail(f"water_e2e_harness --mode {mode} failed (rc={res.returncode}):\nSTDERR: {res.stderr}\nSTDOUT: {res.stdout}")
        try:
            return json.loads(res.stdout.strip())
        except json.JSONDecodeError as exc:
            pytest.fail(f"Invalid JSON from water_e2e_harness --mode {mode}: {exc}\nRAW:\n{res.stdout}")
    return _runner
