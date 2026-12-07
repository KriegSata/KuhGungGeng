param(
    [ValidateSet('current', 'reviewed')][string]$Profile = 'current',
    [ValidateSet('auto', 'cpu', '0')][string]$Device = 'auto'
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed. See the output above." }
}

# Never reuse an unknown server: it may be running an older checkout without a model.
foreach ($port in @(8000, 5173)) {
    $probe = [System.Net.Sockets.TcpClient]::new()
    try {
        $connected = $probe.ConnectAsync('127.0.0.1', $port).Wait(500)
        if ($connected -and $probe.Connected) {
            throw "Port $port is already in use. Stop the existing app, then run this command again."
        }
    } catch [System.AggregateException] {
        # Connection refused means the port is available.
    } finally { $probe.Dispose() }
}

$assets = Get-Content -LiteralPath 'models/runtime-assets.json' -Raw | ConvertFrom-Json
$selected = $assets.profiles.$Profile
$checkpoint = Join-Path $PWD $assets.assets.($selected.classifier).path
if (-not (Test-Path -LiteralPath $checkpoint)) {
    throw 'Bundled checkpoint is missing. Pull the model files and run scripts/check_runtime_assets.py. No retraining is required.'
}

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    $systemNode = Join-Path $env:ProgramFiles 'nodejs'
    if (Test-Path "$systemNode/node.exe") { $env:PATH = "$systemNode;$env:PATH" }
    $localNode = Join-Path $PWD '.cache/node/node-v24.11.1-win-x64'
    if (Test-Path "$localNode/node.exe") { $env:PATH = "$localNode;$env:PATH" }
}
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw 'Install Node.js 24 or newer, then run this command again.'
}
$environment = @('.venv-training', '.venv', '.venv-annotation') | Where-Object {
    (Test-Path "$_/Scripts/python.exe") -and (Test-Path "$_/Lib/site-packages/ultralytics")
} | Select-Object -First 1
if (-not $environment -or -not (Test-Path 'node_modules/vite/bin/vite.js')) {
    throw 'Local dependencies are missing. Follow the one-time setup in README.md, then run this script again.'
}
$appPython = (Resolve-Path "$environment/Scripts/python.exe").Path
Invoke-Checked $appPython @('scripts/check_runtime_assets.py', '--profile', $Profile)
if ($Device -eq 'auto') {
    $Device = (& $appPython -c "import torch; print('0' if torch.cuda.is_available() else 'cpu')").Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Could not detect the inference device.' }
}

# Process environment takes precedence over old .env values; this command is for local use.
$names = @('APP_ENV', 'EXPERIMENTAL_CLASSIFIER', 'EXPERIMENTAL_CRAB_DETECTOR', 'USE_BUNDLED_CLASSIFIER', 'MODEL_MANIFEST',
    'LIVE_PIPELINE_V2', 'VITE_LIVE_PIPELINE_V2', 'LIVE_CLASSIFIER_DEVICE', 'LIVE_DETECTOR_DEVICE',
    'SHELLFIE_API_TARGET', 'YOLO_OFFLINE', 'YOLO_AUTOINSTALL')
$previous = @{}
foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
$backend = $null
try {
    $env:APP_ENV = 'development'
    $env:EXPERIMENTAL_CLASSIFIER = $checkpoint
    $env:USE_BUNDLED_CLASSIFIER = 'true'
    $env:MODEL_MANIFEST = ''
    $env:EXPERIMENTAL_CRAB_DETECTOR = if ($selected.detector) { Join-Path $PWD $assets.assets.($selected.detector).path } else { '' }
    $env:LIVE_PIPELINE_V2 = if ($selected.live_v2) { 'true' } else { 'false' }
    $env:VITE_LIVE_PIPELINE_V2 = $env:LIVE_PIPELINE_V2
    $env:LIVE_CLASSIFIER_DEVICE = $Device
    $env:LIVE_DETECTOR_DEVICE = $Device
    $env:SHELLFIE_API_TARGET = 'http://127.0.0.1:8000'
    $env:YOLO_OFFLINE = 'true'
    $env:YOLO_AUTOINSTALL = 'false'
    New-Item -ItemType Directory -Force '.cache' | Out-Null
    $backend = Start-Process -FilePath $appPython -ArgumentList @('-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '8000') -WindowStyle Hidden -PassThru -RedirectStandardOutput '.cache/app-backend.log' -RedirectStandardError '.cache/app-backend-errors.log'
    $loaded = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($backend.HasExited) { throw 'Backend startup failed. See .cache/app-backend-errors.log.' }
        try {
            $model = Invoke-RestMethod 'http://127.0.0.1:8000/api/model' -TimeoutSec 2
            if (-not $model.available) { throw 'Backend has no model loaded.' }
            $loaded = $true
            break
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $loaded) { throw 'The trained model did not become ready. See .cache/app-backend-errors.log.' }
    Write-Host "Model loaded: $($model.version). No training required."
    Write-Host "Profile: $Profile; live inference device: $Device. Models remain experimental."
    Write-Host 'Open http://127.0.0.1:5173. Press Ctrl+C to stop the app.'
    Invoke-Checked 'npm.cmd' @('run', 'dev', '--', '--port', '5173', '--strictPort')
} finally {
    if ($backend -and -not $backend.HasExited) { Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue }
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
}
