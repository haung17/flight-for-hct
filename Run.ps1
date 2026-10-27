param(
    [ValidateSet('preview','daily','alert','demo','check','test-discord','tests','auto','manual-review')]
    [string]$Mode = 'preview'
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$taskCandidates = @(
    (Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),
    'C:\Program Files\Python312\python.exe'
)
$taskPython = $null
foreach ($taskCandidate in $taskCandidates) {
    if (Test-Path -LiteralPath $taskCandidate) { $taskPython = $taskCandidate; break }
}
if (-not $taskPython) {
    $taskCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($taskCommand -and $taskCommand.Source -notlike '*WindowsApps*') { $taskPython = $taskCommand.Source }
}
if (-not $taskPython) { throw 'Python 3.12+ was not found. Install a system-wide Python; no venv is required.' }
$env:PYTHONUTF8 = '1'
switch ($Mode) {
    'tests' { & $taskPython -m unittest discover -s tests -v }
    'demo' { & $taskPython flight_watch.py --demo --mode daily }
    'check' { & $taskPython flight_watch.py --check-config }
    'test-discord' { & $taskPython flight_watch.py --test-discord }
    default { & $taskPython flight_watch.py --mode $Mode }
}
exit $LASTEXITCODE
