# Run the mail fetch once and append the report to data\mail_fetch.log (ignored by git).
# Extra arguments go to fetch-mail, for example: .\scripts\fetch-mail.ps1 --dry-run
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = 'python' }
$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$output = & $python -m jobwatch_intake fetch-mail --data data --limit 200 @args 2>&1 |
    ForEach-Object { "$_" }
$code = $LASTEXITCODE

New-Item -ItemType Directory -Force -Path (Join-Path $root 'data') | Out-Null
$log = Join-Path $root 'data\mail_fetch.log'
# Keep the log small: it holds job titles and company names.
if ((Test-Path -LiteralPath $log) -and (Get-Item -LiteralPath $log).Length -gt 1MB) {
    Remove-Item -LiteralPath $log
}
@("--- $(Get-Date -Format s), exit $code") + $output | Add-Content -LiteralPath $log -Encoding UTF8
$output
exit $code
