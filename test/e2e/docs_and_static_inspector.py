"""Static C/C++ safety/purity scanner, PlatformIO verifier, and Markdown Docs/BOM parser.

Independent opaque-box verifier for Features F7, F13, F14 and cross-artifact consistency.
"""

from __future__ import annotations

import configparser
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any


# ---------------------------------------------------------------------------
# Comment & String Stripping for C/C++
# ---------------------------------------------------------------------------

def strip_cpp_comments(text: str) -> str:
    """Remove // and /* */ comments while preserving string literals and newlines."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"' or ch == "'":
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                i += 1
                if c == quote:
                    break
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def strip_cpp_comments_and_strings(text: str) -> str:
    """Remove comments AND string literal interiors so prose inside strings won't trigger identifier scans."""
    no_comments = strip_cpp_comments(text)
    out: list[str] = []
    i = 0
    n = len(no_comments)
    while i < n:
        ch = no_comments[i]
        if ch == '"':
            out.append('""')
            i += 1
            while i < n:
                c = no_comments[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
                if c == '"':
                    break
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _iter_cpp_files(root_dir: Path) -> list[Path]:
    if not root_dir.exists():
        return []
    exts = {".h", ".hpp", ".c", ".cpp", ".cc", ".ino"}
    return sorted(p for p in root_dir.rglob("*") if p.is_file() and p.suffix.lower() in exts)


# ---------------------------------------------------------------------------
# Static C/C++ Purity, Scope & Hardware Pinout Scans
# ---------------------------------------------------------------------------

FORBIDDEN_WATER_CORE_INCLUDES = re.compile(
    r'#\s*include\s*[<"](?:Arduino|WiFi[^">]*|Wire|HardwareSerial|Blynk[^">]*|esp_sleep|esp_wifi|esp_now|driver/gpio|secrets)\.h[>"]',
    re.IGNORECASE,
)
FORBIDDEN_WATER_CORE_SYMBOLS = re.compile(
    r"\b(?:Blynk|WiFi|Serial1|Wire|esp_deep_sleep_start|gpio_hold_en)\b"
)
PUMP_CONTROL_RE = re.compile(
    r"\b(?:pump_?(?:on|off|ctrl|pin|relay|state)|start_?pump|stop_?pump|water_?pump|relay_?(?:pin|ctrl)|motor_?(?:on|off|pin))\b",
    re.IGNORECASE,
)
ESPNOW_RE = re.compile(r"\b(?:esp_now|espnow)\b|esp_now\.h", re.IGNORECASE)


def scan_water_core_purity(sut_root: Path) -> list[str]:
    wc_dir = sut_root / "lib" / "water_core"
    if not wc_dir.exists():
        return [f"Missing {wc_dir}"]
    files = _iter_cpp_files(wc_dir)
    if not files:
        return [f"No C/C++ files found under {wc_dir}"]
    violations: list[str] = []
    for f in files:
        raw = f.read_text(encoding="utf-8", errors="replace")
        no_cmt = strip_cpp_comments(raw)
        no_str = strip_cpp_comments_and_strings(raw)
        for m in FORBIDDEN_WATER_CORE_INCLUDES.finditer(no_cmt):
            violations.append(f"{f.relative_to(sut_root)}: forbidden include {m.group(0)}")
        for m in FORBIDDEN_WATER_CORE_SYMBOLS.finditer(no_str):
            violations.append(f"{f.relative_to(sut_root)}: forbidden Arduino/ESP symbol {m.group(0)}")
    return violations


def scan_zero_pump_control(sut_root: Path) -> list[str]:
    violations: list[str] = []
    for sub in (sut_root / "lib" / "water_core", sut_root / "src"):
        if not sub.exists():
            violations.append(f"Missing directory {sub}")
            continue
        for f in _iter_cpp_files(sub):
            no_str = strip_cpp_comments_and_strings(f.read_text(encoding="utf-8", errors="replace"))
            for m in PUMP_CONTROL_RE.finditer(no_str):
                violations.append(f"{f.relative_to(sut_root)}: pump/relay symbol '{m.group(0)}'")
    return violations


def scan_zero_espnow(sut_root: Path) -> list[str]:
    violations: list[str] = []
    for sub in (sut_root / "lib" / "water_core", sut_root / "src"):
        if not sub.exists():
            violations.append(f"Missing directory {sub}")
            continue
        for f in _iter_cpp_files(sub):
            no_cmt = strip_cpp_comments(f.read_text(encoding="utf-8", errors="replace"))
            for m in ESPNOW_RE.finditer(no_cmt):
                violations.append(f"{f.relative_to(sut_root)}: ESP-NOW reference '{m.group(0)}'")
    pio_ini = sut_root / "platformio.ini"
    if pio_ini.exists():
        txt = pio_ini.read_text(encoding="utf-8", errors="replace")
        for m in ESPNOW_RE.finditer(txt):
            violations.append(f"platformio.ini: ESP-NOW reference '{m.group(0)}'")
    return violations


def scan_blynk_transport_nonblocking(sut_root: Path) -> dict[str, Any]:
    src_dir = sut_root / "src"
    files = [p for p in _iter_cpp_files(src_dir) if "blynk" in p.name.lower()]
    all_src_files = _iter_cpp_files(src_dir)
    blocking_calls: list[str] = []
    for f in all_src_files:
        no_str = strip_cpp_comments_and_strings(f.read_text(encoding="utf-8", errors="replace"))
        if re.search(r"\bBlynk\s*\.\s*begin\s*\(", no_str):
            blocking_calls.append(str(f.relative_to(sut_root)))

    combined = "\n".join(
        strip_cpp_comments(f.read_text(encoding="utf-8", errors="replace")) for f in files
    )
    return {
        "blynk_files": [str(f.relative_to(sut_root)) for f in files],
        "blocking_blynk_begin_files": blocking_calls,
        "inherits_itelemetry": bool(re.search(r":\s*public\s+(?:water_core::)?ITelemetryTransport\b", combined)),
        "has_blynk_config": bool(re.search(r"\bBlynk\s*\.\s*config\s*\(", combined)),
        "has_blynk_connect": bool(re.search(r"\bBlynk\s*\.\s*connect\s*\(", combined)),
        "has_blynk_virtual_write": bool(re.search(r"\bBlynk\s*\.\s*virtualWrite\s*\(", combined)),
        "has_blynk_log_event": bool(re.search(r"\bBlynk\s*\.\s*logEvent\s*\(", combined)),
        "event_names_present": {
            ev: bool(re.search(ev, combined, re.IGNORECASE))
            for ev in ("low_water", "tank_full", "low_battery", "sensor_fault")
        },
    }


def scan_esp32_hal_gpios_and_sleep(sut_root: Path) -> dict[str, Any]:
    src_dir = sut_root / "src"
    hal_files = [p for p in _iter_cpp_files(src_dir) if "esp32hal" in p.name.lower() or p.name.lower() == "main.cpp"]
    combined_no_cmt = "\n".join(
        strip_cpp_comments(f.read_text(encoding="utf-8", errors="replace")) for f in hal_files
    )
    combined_no_str = "\n".join(
        strip_cpp_comments_and_strings(f.read_text(encoding="utf-8", errors="replace")) for f in hal_files
    )
    # Extract pin constants or GPIO_NUM_X or raw GPIO numbers in pin assignments
    assigned_strapping: list[str] = []
    for bad_pin in (2, 8, 9, 20, 21):
        patterns = [
            rf"\bGPIO_NUM_{bad_pin}\b",
            rf"\bPIN_[A-Z0-9_]*\s*=\s*{bad_pin}\b",
            rf"#\s*define\s+[A-Z0-9_]*PIN[A-Z0-9_]*\s+{bad_pin}\b",
            rf"\b(?:SDA|SCL|RX|TX|PWR)[A-Z0-9_]*\s*=\s*{bad_pin}\b",
            rf"\b(?:pinMode|digitalWrite|digitalRead|gpio_hold_en|gpio_hold_dis)\s*\(\s*(?:GPIO_NUM_)?{bad_pin}\b",
            rf"\bWire\.begin\s*\([^)]*\b{bad_pin}\b",
            rf"\bSerial1\.begin\s*\([^)]*\b{bad_pin}\b",
        ]
        for pat in patterns:
            if re.search(pat, combined_no_str, re.IGNORECASE):
                assigned_strapping.append(f"GPIO{bad_pin} matched {pat}")

    required_pins = {
        0: bool(re.search(r"\b(?:GPIO_NUM_0|0)\b", combined_no_str)),
        1: bool(re.search(r"\b(?:GPIO_NUM_1|1)\b", combined_no_str)),
        5: bool(re.search(r"\b(?:GPIO_NUM_5|5)\b", combined_no_str)),
        6: bool(re.search(r"\b(?:GPIO_NUM_6|6)\b", combined_no_str)),
        7: bool(re.search(r"\b(?:GPIO_NUM_7|7)\b", combined_no_str)),
    }
    has_0x36 = bool(re.search(r"\b0x36\b", combined_no_cmt))
    # Also check water_core headers for 0x36 if Esp32Hal delegates to Max17048Driver
    wc_files = _iter_cpp_files(sut_root / "lib" / "water_core")
    wc_combined = "\n".join(strip_cpp_comments(f.read_text(encoding="utf-8", errors="replace")) for f in wc_files)
    has_0x36_anywhere = has_0x36 or bool(re.search(r"\b0x36\b", wc_combined))

    return {
        "hal_files": [str(f.relative_to(sut_root)) for f in hal_files],
        "required_pins_referenced": required_pins,
        "has_gpio_hold_en": bool(re.search(r"\bgpio_hold_en\s*\(", combined_no_str)),
        "has_gpio_hold_dis": bool(re.search(r"\bgpio_hold_dis\s*\(", combined_no_str)),
        "has_deep_sleep_hold_en": bool(re.search(r"\bgpio_deep_sleep_hold_en\s*\(", combined_no_str)),
        "has_deep_sleep_hold_dis": bool(re.search(r"\bgpio_deep_sleep_hold_dis\s*\(", combined_no_str)),
        "has_esp_deep_sleep_start": bool(re.search(r"\besp_deep_sleep_start\s*\(", combined_no_str)),
        "has_wifi_begin": bool(re.search(r"\bWiFi\.begin\s*\(", combined_no_str)),
        "has_wifi_disconnect_or_off": bool(
            re.search(r"\bWiFi\.(?:disconnect|mode)\s*\(", combined_no_str)
            or re.search(r"\bWIFI_OFF\b", combined_no_str)
        ),
        "has_bounded_timeout_loop": bool(
            re.search(r"\bmillis\s*\(", combined_no_str) and re.search(r"\btimeout", combined_no_str, re.IGNORECASE)
        ),
        "has_i2c_0x36": has_0x36_anywhere,
        "assigned_strapping_or_reserved": assigned_strapping,
    }


def scan_secrets_hygiene(sut_root: Path) -> list[str]:
    issues: list[str] = []
    src_dir = sut_root / "src"
    example_path = src_dir / "secrets.h.example"
    if not example_path.exists():
        issues.append("Missing src/secrets.h.example")
    else:
        ex_txt = example_path.read_text(encoding="utf-8", errors="replace")
        for kw in ("WIFI", "BLYNK", "TOKEN"):
            if kw not in ex_txt.upper():
                issues.append(f"src/secrets.h.example missing '{kw}' placeholder define")
        # Ensure example does not contain a real 32-char random-looking token without placeholder hints
        for m in re.finditer(r'"([A-Za-z0-9_-]{32})"', ex_txt):
            tok = m.group(1)
            if not any(h in tok.upper() for h in ("YOUR", "PLACEHOLDER", "EXAMPLE", "CHANGE", "XXXX", "0000")):
                issues.append(f"src/secrets.h.example appears to contain a real 32-char token: {tok}")

    # Real src/secrets.h must not be committed/present as a tracked secret file in SUT_ROOT
    # Wait: during local dev a user might have secrets.h untracked, OR check git status if git repo;
    # at minimum scan all tracked-like source files (*.cpp, *.h except secrets.h) for real tokens/passwords.
    for f in _iter_cpp_files(src_dir):
        if f.name == "secrets.h":
            continue
        txt = strip_cpp_comments(f.read_text(encoding="utf-8", errors="replace"))
        for m in re.finditer(r'#\s*define\s+(?:BLYNK_AUTH_TOKEN|WIFI_PASS(?:WORD)?)\s+"([^"]+)"', txt):
            val = m.group(1)
            if not any(h in val.upper() for h in ("YOUR", "PLACEHOLDER", "EXAMPLE", "CHANGE", "TEST", "XXXX", "DUMMY")):
                if len(val) >= 16:
                    issues.append(f"Potential hardcoded credential in {f.relative_to(sut_root)}: {m.group(0)}")
    return issues


# ---------------------------------------------------------------------------
# PlatformIO INI & Build Runner
# ---------------------------------------------------------------------------

def parse_platformio_ini(sut_root: Path) -> dict[str, dict[str, str]]:
    ini_path = sut_root / "platformio.ini"
    if not ini_path.exists():
        raise FileNotFoundError(f"Missing platformio.ini at {ini_path}")
    cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    cp.read(ini_path, encoding="utf-8")
    return {sec: dict(cp.items(sec)) for sec in cp.sections()}


def resolve_pio_command() -> list[str] | None:
    exe = shutil.which("pio")
    if exe:
        return [exe]
    res = subprocess.run(
        [sys.executable, "-m", "platformio", "--version"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode == 0:
        return [sys.executable, "-m", "platformio"]
    return None


def run_pio_build(sut_root: Path, env_name: str) -> tuple[int, str, Path, Path]:
    cmd_base = resolve_pio_command()
    if cmd_base is None:
        raise RuntimeError("PlatformIO CLI ('pio' / 'python -m platformio') is not installed or not on PATH")
    ini_path = sut_root / "platformio.ini"
    if not ini_path.exists():
        raise FileNotFoundError(f"Missing platformio.ini at {ini_path}")
    res = subprocess.run(
        [*cmd_base, "run", "-d", str(sut_root), "-e", env_name],
        capture_output=True,
        text=True,
        timeout=600,
    )
    out = (res.stdout or "") + "\n" + (res.stderr or "")
    elf_path = sut_root / ".pio" / "build" / env_name / "firmware.elf"
    bin_path = sut_root / ".pio" / "build" / env_name / "firmware.bin"
    return res.returncode, out, elf_path, bin_path


def find_riscv_nm() -> Path | None:
    home = Path.home()
    pkg_dir = home / ".platformio" / "packages"
    if not pkg_dir.exists():
        return None
    for p in pkg_dir.glob("toolchain-riscv32-esp*/bin/riscv32-esp-elf-nm*"):
        if p.is_file():
            return p
    return None


def inspect_elf_forbidden_symbols(elf_path: Path) -> list[str]:
    nm = find_riscv_nm()
    if nm is None or not elf_path.exists():
        return []
    res = subprocess.run([str(nm), "-C", str(elf_path)], capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        return []
    bad: list[str] = []
    for line in res.stdout.splitlines():
        if re.search(r"\b(?:esp_now|espnow)\b", line, re.IGNORECASE) or PUMP_CONTROL_RE.search(line):
            bad.append(line.strip())
    return bad


# ---------------------------------------------------------------------------
# Markdown Docs & BOM Parsers
# ---------------------------------------------------------------------------

def strip_markdown_fenced_blocks(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.DOTALL)


def parse_markdown_tables(text: str) -> list[list[dict[str, str]]]:
    """Parse GitHub-flavored markdown tables into a list of tables (each a list of row dicts)."""
    lines = text.splitlines()
    tables: list[list[dict[str, str]]] = []
    i = 0
    while i < len(lines) - 1:
        line = lines[i].strip()
        sep = lines[i + 1].strip()
        if "|" in line and re.match(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?$", sep):
            headers = [c.strip().strip("`*_ ") for c in line.strip("|").split("|")]
            rows: list[dict[str, str]] = []
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                row = {}
                for idx, hdr in enumerate(headers):
                    row[hdr.lower()] = cells[idx] if idx < len(cells) else ""
                rows.append(row)
                i += 1
            tables.append(rows)
            continue
        i += 1
    return tables


def extract_bom_designators(bom_md_text: str) -> tuple[dict[str, str], list[str]]:
    """Return ({designator: full_row_text}, legacy_designators_found_in_bom_rows)."""
    found: dict[str, str] = {}
    legacy: list[str] = []
    tables = parse_markdown_tables(bom_md_text)
    des_token_re = re.compile(r"\b([A-Za-z]+\d+)\b")
    for tbl in tables:
        for row in tbl:
            # Find the column most likely holding designator(s)
            row_joined = " | ".join(row.values())
            des_cell = ""
            for k, v in row.items():
                if "designator" in k or "ref" in k or "id" == k:
                    des_cell = v
                    break
            if not des_cell:
                # Fallback to first column
                des_cell = next(iter(row.values()), "")
            # Expand range notation like C1..C5 or R1-R6 if present, plus explicit tokens
            tokens = des_token_re.findall(des_cell)
            for m_rng in re.finditer(r"\b([A-Za-z]+)(\d+)\s*(?:\.\.|-|–)\s*\1?(\d+)\b", des_cell):
                pfx, s_i, e_i = m_rng.group(1), int(m_rng.group(2)), int(m_rng.group(3))
                if 0 < e_i - s_i <= 20:
                    for k_num in range(s_i, e_i + 1):
                        tokens.append(f"{pfx}{k_num}")
            for tok in tokens:
                up = tok.upper()
                if up in {"U2", "U9", "U10"}:
                    legacy.append(f"{up} in row: {row_joined}")
                if re.match(r"^(?:U|H|Q|SW|D|R|C)\d+$", up):
                    found.setdefault(up, row_joined)
    return found, legacy


def extract_pinout_gpios(pinout_md_text: str) -> dict[int, str]:
    """Extract {gpio_num: row_text} from markdown tables in PINOUT_AND_ASSEMBLY.md."""
    gpios: dict[int, str] = {}
    for tbl in parse_markdown_tables(pinout_md_text):
        for row in tbl:
            joined = " | ".join(row.values())
            for m in re.finditer(r"\bGPIO\s*(\d+)\b", joined, re.IGNORECASE):
                num = int(m.group(1))
                gpios.setdefault(num, joined)
    return gpios


def extract_relative_md_links(text: str) -> list[str]:
    clean = strip_markdown_fenced_blocks(text)
    links: list[str] = []
    for m in re.finditer(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", clean):
        target = m.group(1).strip()
        if not target or target.startswith(("#", "http://", "https://", "mailto:")):
            continue
        links.append(target.split("#", 1)[0])
    return links


def check_docs_prohibit_pump_and_espnow(docs_texts: dict[str, str]) -> list[str]:
    """Ensure docs contain zero pump-control or ESP-NOW instructional/code usage while permitting explicit negations."""
    issues: list[str] = []
    negation_ctx = re.compile(
        r"\b(?:no|not|without|zero|never|excluded|prohibited|scope|only\s+monitoring|instead\s+of)\b",
        re.IGNORECASE,
    )
    for fname, txt in docs_texts.items():
        for lineno, line in enumerate(txt.splitlines(), 1):
            for kw_name, kw_re in (
                ("pump control", re.compile(r"\b(?:water\s+pump|pump\s+control|pump\s+relay|start\s+pump|activate\s+pump)\b", re.IGNORECASE)),
                ("ESP-NOW", re.compile(r"\b(?:esp-now|esp_now|espnow)\b", re.IGNORECASE)),
            ):
                if kw_re.search(line) and not negation_ctx.search(line):
                    issues.append(f"{fname}:{lineno} mentions '{kw_name}' without explicit exclusion/negation: {line.strip()}")
    return issues
