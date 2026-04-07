Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$PythonCandidates = @(
    Join-Path $ProjectRoot '.venv\Scripts\python.exe'
    Join-Path $ProjectRoot 'venv\Scripts\python.exe'
)

$Python = $null
foreach ($Candidate in $PythonCandidates) {
    if (Test-Path $Candidate) {
        $Python = $Candidate
        break
    }
}

if (-not $Python) {
    $Python = (Get-Command python -ErrorAction Stop).Source
}

& $Python (Join-Path $ProjectRoot 'main.py')
