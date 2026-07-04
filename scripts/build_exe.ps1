Param(
    [switch]$Clean,
    [switch]$Release,
    # Single KunClaw.exe only (no _internal folder). Same total size roughly; slower cold start (extracts to TEMP).
    [switch]$OneFile
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot

if ($Release) {
    $Clean = $true
}

if ($Clean) {
    Remove-Item -Recurse -Force "$repoRoot\build" -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force "$repoRoot\dist" -ErrorAction SilentlyContinue
    Remove-Item -Force "$repoRoot\KunClaw.spec" -ErrorAction SilentlyContinue
}

if ($Release) {
    python -m pip install -U pip
    python -m pip install -e .
    python -m pip install pyinstaller
} else {
    # Fast mode: avoid repeated installs; only install PyInstaller if missing.
    python -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) {
        python -m pip install pyinstaller
    }
}

$pyiArgs = @(
  "--noconfirm",
  "--name", "KunClaw",
  "--windowed",
  "--hidden-import", "jiter.jiter",
  "--collect-all", "jiter",
  "--exclude-module", "PyQt5",
  "--exclude-module", "PyQt6",
  "--exclude-module", "PySide2",
  "--exclude-module", "PySide6",
  "--exclude-module", "IPython",
  "--exclude-module", "matplotlib",
  "--exclude-module", "pandas",
  "--exclude-module", "scipy",
  "--exclude-module", "sklearn",
  "--exclude-module", "jupyter",
  "--exclude-module", "jupyterlab",
  "--exclude-module", "notebook",
  "--exclude-module", "nbconvert",
  "--exclude-module", "nbformat",
  "--exclude-module", "pyarrow",
  "--exclude-module", "dask",
  "--exclude-module", "distributed",
  "--exclude-module", "xarray",
  "--exclude-module", "bokeh",
  "--exclude-module", "skimage",
  "--exclude-module", "astropy",
  "--exclude-module", "numba",
  "--exclude-module", "llvmlite",
  "--exclude-module", "pytest",
  "--exclude-module", "sphinx",
  "--exclude-module", "openpyxl",
  "--exclude-module", "tables",
  "--exclude-module", "sqlalchemy",
  "--paths", "$repoRoot\src",
  "$repoRoot\scripts\kunclaw_gui_launcher.py"
)

if ($Clean) {
    $pyiArgs = @("--clean") + $pyiArgs
}

if ($OneFile) {
    $pyiArgs = @("--onefile") + $pyiArgs
}

if ($Release) {
    # Release mode keeps broad collection for maximum runtime compatibility.
    $pyiArgs = @("--collect-all", "openai") + $pyiArgs
}

python -m PyInstaller @pyiArgs

Write-Host ""
if ($OneFile) {
    Write-Host "Build complete (one-file): $repoRoot\dist\KunClaw.exe"
    Write-Host "Distribute only this exe; put .env beside it or set OPENAI_API_KEY in the system environment."
} else {
    Write-Host "Build complete (one-dir): $repoRoot\dist\KunClaw\KunClaw.exe + _internal\"
    Write-Host "Distribute the whole KunClaw folder. Put .env next to the exe, or set OPENAI_API_KEY in the system environment."
}
if ($Release) {
    Write-Host "Build mode: release (clean + pip upgrade)."
} else {
    Write-Host "Build mode: fast (default, minimal scan). Use -Release for clean production build."
}
if ($OneFile) {
    Write-Host "Packaging: onefile (-OneFile). Without -OneFile, PyInstaller uses onedir (exe + _internal)."
}

