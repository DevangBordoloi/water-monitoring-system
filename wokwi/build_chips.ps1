# Rebuild Wokwi Custom Chips (.chip.c -> .chip.wasm) using ziglang (pip install ziglang)
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$chipsDir = Join-Path $repoRoot "wokwi\chips"

$chips = @("max17048", "water_sensor_uart")
foreach ($name in $chips) {
    $src = Join-Path $chipsDir "$name.chip.c"
    $out = Join-Path $chipsDir "$name.chip.wasm"
    Write-Host "[wokwi] Compiling $name.chip.c -> $name.chip.wasm ..."
    python -m ziglang cc -target wasm32-freestanding -Os "-Wl,--export-table" "-Wl,--no-entry" "-Wl,--strip-all" -Werror -I "$chipsDir" "$src" -o "$out"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to compile $src"
    }
}

Get-Item (Join-Path $chipsDir "*.chip.wasm") | Select-Object Name, Length | Format-Table -AutoSize
Write-Host "[wokwi] Done."
