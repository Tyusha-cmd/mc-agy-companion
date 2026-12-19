# One-click bootstrap for MC AGY Companion (Windows)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

foreach ($d in @("models", "kb", "runtime", "assets")) {
    New-Item -ItemType Directory -Path (Join-Path $Root $d) -Force | Out-Null
}

# 1. Check Python 3.12+ and create .venv
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv venv --python 3.12 "$Root\.venv"
    } else {
        python -m venv "$Root\.venv"
    }
}
$Py = "$Root\.venv\Scripts\python.exe"
if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv pip install --python $Py -r "$Root\requirements.txt"
} else {
    & $Py -m pip install -r "$Root\requirements.txt"
}

# 2. Download SenseVoice-Small (INT8) + Silero VAD
$VadDst = "$Root\models\silero_vad.onnx"
if (-not (Test-Path $VadDst)) {
    Write-Host "Downloading silero_vad.onnx..."
    curl.exe -fSL -o $VadDst "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
}

$SvDir = "$Root\models\sense-voice"
if (-not (Test-Path "$SvDir\model.int8.onnx")) {
    $Tar = "$Root\models\sense-voice.tar.bz2"
    Write-Host "Downloading SenseVoice-Small INT8 (~165MB)..."
    curl.exe -fSL --retry 3 -o $Tar "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09.tar.bz2"
    New-Item -ItemType Directory -Path $SvDir -Force | Out-Null
    tar.exe -xjf $Tar -C "$Root\models"
    $Extracted = Get-ChildItem "$Root\models" -Directory | Where-Object { $_.Name -like "sherpa-onnx-sense-voice-*" } | Select-Object -First 1
    Copy-Item "$($Extracted.FullName)\*" $SvDir -Recurse -Force
    Remove-Item $Extracted.FullName -Recurse -Force
    Remove-Item $Tar -Force
}

# 3. Build local MC knowledge base & icon & default config
& $Py "$Root\scripts\make_icon.py"
if (-not (Test-Path "$Root\config.json")) {
    Copy-Item "$Root\config.example.json" "$Root\config.json"
}
try {
    & $Py "$Root\scripts\build_mc_kb.py"
} catch {
    Write-Warning "Auto KB build skipped: $_"
}

# 4. Create Desktop shortcut
$Desktop = [Environment]::GetFolderPath("Desktop")
$Wsh = New-Object -ComObject WScript.Shell
$Lnk = $Wsh.CreateShortcut((Join-Path $Desktop "启动MC陪玩.lnk"))
$Lnk.TargetPath = "$Root\start_mc_companion.vbs"
$Lnk.WorkingDirectory = $Root
$Lnk.IconLocation = "$Root\assets\icon.ico"
$Lnk.Description = "启动 MC AGY 语音陪玩搭子（默认静音，Alt+V 开始收音）"
$Lnk.Save()

Write-Host "Setup complete! Ensure Antigravity CLI (`agy`) is installed & signed in, then double-click 启动MC陪玩 on your Desktop."
