[CmdletBinding()]
param(
    [ValidateSet("Debug", "Release")]
    [string]$BuildType = "Debug",

    [ValidateSet("auto", "ninja", "vs")]
    [string]$Generator = "auto",

    [ValidateSet("auto", "msvc", "gcc", "clang")]
    [string]$Compiler = "auto",

    [string]$BuildDir = "build/native",

    [string]$Filter = "",

    [switch]$Clean
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$FullBuildDir = if ([System.IO.Path]::IsPathRooted($BuildDir)) {
    $BuildDir
} else {
    Join-Path $RepoRoot $BuildDir
}

function Import-CmdEnvironment {
    param([Parameter(Mandatory = $true)][string]$BatchFile)
    if (-not (Test-Path $BatchFile)) {
        throw "Batch file not found: $BatchFile"
    }
    $cmdOut = & cmd.exe /c "`"$BatchFile`" >nul 2>&1 && set"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to execute $BatchFile (exit code $LASTEXITCODE)"
    }
    foreach ($line in $cmdOut) {
        $idx = $line.IndexOf('=')
        if ($idx -gt 0) {
            $name = $line.Substring(0, $idx)
            $val  = $line.Substring($idx + 1)
            [System.Environment]::SetEnvironmentVariable($name, $val, "Process")
        }
    }
}

function Find-VisualStudio {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path $vswhere) {
        $jsonText = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -format json
        if ($LASTEXITCODE -eq 0 -and $jsonText) {
            $items = $jsonText | ConvertFrom-Json
            if ($items -is [System.Array] -and $items.Count -gt 0) {
                return $items[0]
            } elseif ($items) {
                return $items
            }
        }
    }
    $fallbackRoot = "C:\Program Files\Microsoft Visual Studio\18\Community"
    if (Test-Path (Join-Path $fallbackRoot "VC\Auxiliary\Build\vcvars64.bat")) {
        return [PSCustomObject]@{
            installationPath    = $fallbackRoot
            installationVersion = "18.0.0.0"
        }
    }
    return $null
}

$useMsvc = $false
$vsInfo = $null

if ($Compiler -eq "msvc" -or ($Compiler -eq "auto" -and -not (Get-Command cl.exe -ErrorAction SilentlyContinue))) {
    $vsInfo = Find-VisualStudio
    if ($vsInfo) {
        $vcvars = Join-Path $vsInfo.installationPath "VC\Auxiliary\Build\vcvars64.bat"
        if (Test-Path $vcvars) {
            Write-Host "[run_native_tests] Initializing MSVC environment from: $vcvars"
            Import-CmdEnvironment -BatchFile $vcvars
            $useMsvc = $true
        }
    } elseif ($Compiler -eq "msvc") {
        throw "MSVC requested, but no Visual Studio installation with VC x64 tools was found."
    }
} elseif (Get-Command cl.exe -ErrorAction SilentlyContinue) {
    $useMsvc = $true
}

$cmakeCmd = Get-Command cmake.exe -ErrorAction SilentlyContinue
if (-not $cmakeCmd) {
    $cmakeCmd = Get-Command cmake -ErrorAction SilentlyContinue
}
if (-not $cmakeCmd) {
    throw "cmake not found on PATH even after Visual Studio probe."
}

if ($Clean -and (Test-Path $FullBuildDir)) {
    Write-Host "[run_native_tests] Cleaning $FullBuildDir"
    Remove-Item -Recurse -Force $FullBuildDir
}

$hasNinja = [bool](Get-Command ninja.exe -ErrorAction SilentlyContinue) -or [bool](Get-Command ninja -ErrorAction SilentlyContinue)
$selectedGen = ""
$isMultiConfig = $false

if ($Generator -eq "ninja" -or ($Generator -eq "auto" -and $hasNinja)) {
    $selectedGen = "Ninja"
    $isMultiConfig = $false
} elseif ($Generator -eq "vs" -or ($Generator -eq "auto" -and $useMsvc)) {
    $majorVer = 18
    if ($vsInfo -and $vsInfo.installationVersion) {
        $majorVer = [int]($vsInfo.installationVersion.Split('.')[0])
    }
    switch ($majorVer) {
        18 { $selectedGen = "Visual Studio 18 2026" }
        17 { $selectedGen = "Visual Studio 17 2022" }
        16 { $selectedGen = "Visual Studio 16 2019" }
        default { throw "Unsupported Visual Studio major version: $majorVer" }
    }
    $isMultiConfig = $true
} elseif ((Get-Command g++ -ErrorAction SilentlyContinue) -or (Get-Command clang++ -ErrorAction SilentlyContinue)) {
    $selectedGen = "Unix Makefiles"
    $isMultiConfig = $false
} else {
    throw "No supported CMake generator found (Ninja, Visual Studio, or Unix Makefiles)."
}

$cmakeArgs = @("-S", $RepoRoot, "-B", $FullBuildDir, "-G", $selectedGen)
if ($isMultiConfig) {
    $cmakeArgs += @("-A", "x64")
} else {
    $cmakeArgs += @("-DCMAKE_BUILD_TYPE=$BuildType")
}

if ($Compiler -eq "gcc") {
    $cmakeArgs += @("-DCMAKE_CXX_COMPILER=g++")
} elseif ($Compiler -eq "clang") {
    $cmakeArgs += @("-DCMAKE_CXX_COMPILER=clang++")
} elseif ($useMsvc -and $selectedGen -eq "Ninja") {
    $cmakeArgs += @("-DCMAKE_CXX_COMPILER=cl")
}

Write-Host "[run_native_tests] Configuring ($selectedGen, $BuildType)..."
& $cmakeCmd.Source @cmakeArgs
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$buildArgs = @("--build", $FullBuildDir)
if ($isMultiConfig) {
    $buildArgs += @("--config", $BuildType)
}
Write-Host "[run_native_tests] Building..."
& $cmakeCmd.Source @buildArgs
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$ctestCmd = Get-Command ctest.exe -ErrorAction SilentlyContinue
if (-not $ctestCmd) {
    $ctestCmd = Get-Command ctest -ErrorAction SilentlyContinue
}
if (-not $ctestCmd) {
    throw "ctest not found on PATH."
}

$ctestArgs = @("--test-dir", $FullBuildDir, "--output-on-failure")
if ($isMultiConfig) {
    $ctestArgs += @("-C", $BuildType)
}
if ($Filter) {
    $ctestArgs += @("-R", $Filter)
}

Write-Host "[run_native_tests] Running CTest..."
& $ctestCmd.Source @ctestArgs
exit $LASTEXITCODE
