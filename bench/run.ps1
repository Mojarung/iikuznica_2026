[CmdletBinding()]
param(
    [ValidateSet('readers', 'search', 'model')]
    [string] $Mode = 'readers',
    [string] $BaseUrl = 'http://host.docker.internal:8000',
    [string] $Network,
    [ValidateRange(0, 86400)]
    [int] $WarmupSeconds = 120,
    [ValidateRange(1, 86400)]
    [int] $MeasureSeconds = 600,
    [ValidateRange(0, 10000)]
    [int] $Vus = 0,
    [string] $ResultsDirectory = (Join-Path $PSScriptRoot 'results')
)

$ErrorActionPreference = 'Stop'
$image = 'grafana/k6:2.4.0@sha256:d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276'
$resultsPath = (New-Item -ItemType Directory -Path $ResultsDirectory -Force).FullName
$reportName = "$Mode-$(Get-Date -Format 'yyyyMMdd-HHmmss').json"
$options = @(
    'run', '--rm',
    '--mount', "type=bind,source=$PSScriptRoot,target=/bench,readonly",
    '--mount', "type=bind,source=$resultsPath,target=/results",
    '--env', "BASE_URL=$BaseUrl",
    '--env', "MODE=$Mode",
    '--env', "WARMUP_SECONDS=$WarmupSeconds",
    '--env', "MEASURE_SECONDS=$MeasureSeconds",
    '--env', "SUMMARY_PATH=/results/$reportName"
)
if ($Network) { $options += @('--network', $Network) }
if ($Vus -gt 0) { $options += @('--env', "VUS=$Vus") }
& docker @options $image run --quiet /bench/load.js
exit $LASTEXITCODE
