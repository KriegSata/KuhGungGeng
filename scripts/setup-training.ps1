param(
    [switch]$CheckOnly,
    [string]$Report = '.cache/training-check.json'
)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

$trainingPython = Join-Path $PWD '.venv-training/Scripts/python.exe'
if (-not (Test-Path $trainingPython)) {
    if ($CheckOnly) { throw 'Training environment missing. Run this script without -CheckOnly first.' }
    $uvCommand = Get-Command uv -ErrorAction SilentlyContinue
    $uv = if ($uvCommand) { $uvCommand.Source } else { Join-Path $env:USERPROFILE '.local/bin/uv.exe' }
    if (-not (Test-Path $uv)) { throw 'Install uv to create the Python 3.12 training environment.' }
    $python = Join-Path $PWD '.venv/Scripts/python.exe'
    if (-not (Test-Path $python)) {
        Invoke-Checked $uv @('--cache-dir', '.cache/uv', 'python', 'install', '3.12.10', '--install-dir', '.python')
        $python = Join-Path $PWD '.python/cpython-3.12.10-windows-x86_64-none/python.exe'
    }
    Invoke-Checked $uv @('--cache-dir', '.cache/uv', 'venv', '.venv-training', '--python', $python)
}
Invoke-Checked $trainingPython @('-c', "import sys; assert sys.version_info[:2] == (3, 12), 'Training lock targets Python 3.12'")
if (-not $CheckOnly) {
    Invoke-Checked $trainingPython @('-m', 'ensurepip')
    Invoke-Checked $trainingPython @('-m', 'pip', 'install', '--disable-pip-version-check', 'torch==2.7.1+cu128', 'torchvision==0.22.1+cu128', '--index-url', 'https://download.pytorch.org/whl/cu128')
    Invoke-Checked $trainingPython @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements-training.lock', '--extra-index-url', 'https://download.pytorch.org/whl/cu128')
    Invoke-Checked $trainingPython @('-m', 'pip', 'install', '--disable-pip-version-check', '-e', '.[training,test]', '--constraint', 'requirements-training.lock', '--extra-index-url', 'https://download.pytorch.org/whl/cu128')
}
Invoke-Checked $trainingPython @('-m', 'pip', 'check')
Invoke-Checked $trainingPython @('scripts/check_training.py', '--report', $Report)
Write-Host 'Training environment ready. Dependency lock preserved; no dataset training started.'
