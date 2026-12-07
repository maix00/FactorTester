param(
    [Parameter(Mandatory=$true)][string]$Phase1Result,
    [Parameter(Mandatory=$true)][string]$Seed
)
$ErrorActionPreference = 'Stop'
if ($env:COMPUTERNAME -ine 'LeoMax') { throw 'Wrong authorized device' }
if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT) { throw 'Docker endpoint override refused' }
$context = (& docker context show).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Cannot read Docker context' }
$endpoint = & docker context inspect $context --format '{{json .Endpoints.docker.Host}}'
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect Docker context' }
$endpoint = $endpoint | ConvertFrom-Json
if ($endpoint -notin @('npipe:////./pipe/dockerDesktopLinuxEngine','npipe:////./pipe/docker_engine')) { throw 'Remote or unknown Docker context refused' }
$receipt = Get-Content -Raw $Phase1Result | ConvertFrom-Json
if ($receipt.status -ne 'passed' -or $receipt.source_revision -ne 'd91314c497b3499a5149d741079815fe19147b99') { throw 'Exact-source successful phase1 receipt required' }
$image = $receipt.runtime_image_id
if ($image -notmatch '^sha256:[0-9a-f]{64}$') { throw 'Immutable runtime image required' }
$labels = & docker --context $context image inspect $image --format '{{json .Config.Labels}}'
if ($LASTEXITCODE -ne 0) { throw 'Admitted image not available locally' }
$labels = $labels | ConvertFrom-Json
if ($labels.'org.opencontainers.image.revision' -ne $receipt.source_revision -or $labels.'org.traderesearch.runtime.role' -ne 'isolated-execution-acceptance') { throw 'Runtime identity mismatch' }
$manifest = Get-Content -Raw (Join-Path $PSScriptRoot 'manifest.json') | ConvertFrom-Json
$script = (Resolve-Path (Join-Path $PSScriptRoot 'prepare_leomax_phase2.py')).Path
$Seed = (Resolve-Path $Seed).Path
if ((Get-FileHash $script -Algorithm SHA256).Hash -ine $manifest.script_sha256 -or (Get-FileHash $Seed -Algorithm SHA256).Hash -ine $manifest.seed_sha256) { throw 'Input checksum mismatch' }
if ($script.Contains(',') -or $Seed.Contains(',')) { throw 'Comma in mount path refused' }
$volume = 'tr443-phase2-' + [Guid]::NewGuid().ToString('N').Substring(0,10)
& docker --context $context volume create --label tr443.purpose=isolated-phase2 $volume | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Cannot create private fixture volume' }
try {
    & docker --context $context run --rm --pull=never --network=none --read-only --memory=128m --memory-swap=128m --cpus=1 --pids-limit=32 --cap-drop=ALL --security-opt=no-new-privileges --mount "type=volume,source=$volume,target=/acceptance" --mount "type=bind,source=$Seed,target=/seed.sqlite,readonly" --mount "type=bind,source=$script,target=/opt/factortester/app/tests/benchmarks/prepare_leomax_phase2.py,readonly" --entrypoint python $image -m tests.benchmarks.prepare_leomax_phase2 --acceptance-root /acceptance --metadata-seed /seed.sqlite
    if ($LASTEXITCODE -ne 0) { throw 'Private fixture initialization failed' }
    Write-Output "Private volume: $volume (contains newly generated secrets; do not export)"
    Write-Output 'No services started. Replay remains gated on qualified local market data and admitted service images.'
} catch {
    & docker --context $context volume rm $volume | Out-Null
    throw
}
