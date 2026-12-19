# Build full Windows installer: dist\VoxCursor_Setup_1.0.0.exe
# Uses PyInstaller (--onedir for instant app startup) + Inno Setup (LZMA2 single installer)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Error "Virtual environment not found at .venv."
}

# Find Inno Setup compiler (v7 or v6)
$isccCandidates = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 7\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    Write-Error "Inno Setup (ISCC.exe) not found. Install Inno Setup 6 or 7 first."
}
Write-Host "Using Inno Setup compiler: $iscc" -ForegroundColor Cyan

# Ensure UTF-8 BOM on Ukrainian .txt and .iss files so Inno Setup renders Cyrillic properly on every Windows locale
foreach ($relFile in @("installer\POST_INSTALL_UK.txt", "installer\VoxCursor.iss")) {
    $fullPath = Join-Path $PSScriptRoot $relFile
    $text = Get-Content -Path $fullPath -Raw -Encoding UTF8
    [System.IO.File]::WriteAllText($fullPath, $text, (New-Object System.Text.UTF8Encoding($true)))
}

# Stage clean --onedir PyInstaller bundle (fast startup, no temp extraction delay)
$stageDir = Join-Path $PSScriptRoot "build\installer_stage"
if (Test-Path $stageDir) {
    Remove-Item -Recurse -Force $stageDir
}

Write-Host "Step 1/2: Building fast onedir app bundle with PyInstaller..." -ForegroundColor Cyan
& $py -m PyInstaller `
    --noconfirm `
    --clean `
    --onedir `
    --windowed `
    --name VoxCursor `
    --icon (Join-Path $PSScriptRoot "voxcursor.ico") `
    --distpath $stageDir `
    --workpath (Join-Path $PSScriptRoot "build\pyi_onedir") `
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

if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller build failed."
}

Write-Host "Step 2/2: Compiling Windows installer with Inno Setup..." -ForegroundColor Cyan
& $iscc (Join-Path $PSScriptRoot "installer\VoxCursor.iss")
if ($LASTEXITCODE -ne 0) {
    Write-Error "Inno Setup compilation failed."
}

$ver = (& $py -c "import voxcursor; print(voxcursor.__version__)").Trim()
$setupExe = Join-Path $PSScriptRoot "dist\VoxCursor_Setup_$ver.exe"
$sizeMb = [math]::Round((Get-Item $setupExe).Length / 1MB, 1)
Write-Host "`nDone! Windows installer ready: $setupExe ($sizeMb MB)" -ForegroundColor Green
