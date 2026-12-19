# Build standalone VoxCursor.exe (single-file Windows executable, no Python required on target PC)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Error "Virtual environment not found at .venv. Create it first."
}

$hasPyInstaller = & $py -c "import importlib.util; print('1' if importlib.util.find_spec('PyInstaller') else '0')"
if ($hasPyInstaller.Trim() -ne "1") {
    Write-Host "Installing PyInstaller..." -ForegroundColor Cyan
    & $py -m pip install pyinstaller
}

$iconArg = @()
$iconPath = Join-Path $PSScriptRoot "voxcursor.ico"
if (Test-Path $iconPath) {
    $iconArg = @("--icon", $iconPath)
}

Write-Host "Building standalone VoxCursor.exe..." -ForegroundColor Cyan
& $py -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name VoxCursor `
    @iconArg `
    --collect-data _sounddevice_data `
    --collect-data certifi `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    --exclude-module PySide6.QtWebEngineQuick `
    --exclude-module PySide6.QtPdf `
    --exclude-module PySide6.QtPdfWidgets `
    --exclude-module PySide6.Qt3DCore `
    --exclude-module PySide6.Qt3DRender `
    --exclude-module PySide6.Qt3DInput `
    --exclude-module PySide6.Qt3DLogic `
    --exclude-module PySide6.Qt3DExtras `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtQuickWidgets `
    --exclude-module PySide6.QtMultimedia `
    --exclude-module PySide6.QtMultimediaWidgets `
    --exclude-module PySide6.QtCharts `
    --exclude-module PySide6.QtSql `
    --exclude-module PySide6.QtNetwork `
    --exclude-module PySide6.QtOpenGL `
    --exclude-module PySide6.QtOpenGLWidgets `
    --exclude-module PySide6.QtTest `
    --exclude-module PySide6.QtDesigner `
    --exclude-module numpy `
    --exclude-module pytest `
    run.py

$exePath = Join-Path $PSScriptRoot "dist\VoxCursor.exe"
$sizeMb = [math]::Round((Get-Item $exePath).Length / 1MB, 1)
Write-Host "`nDone! Standalone executable: $exePath ($sizeMb MB)" -ForegroundColor Green
