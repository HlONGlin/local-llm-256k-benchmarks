param(
    [ValidateSet('Daily','IQ4','IQ4Cache','IQ3','Strata','StrataQ8','Strata256K')]
    [string]$Profile = 'Daily',

    [ValidateRange(0,40)]
    [int]$CpuMoeLayers,

    [ValidateRange(1,65535)]
    [int]$Port = 8080,

    [switch]$NoAutoCache
)

$ErrorActionPreference = 'Stop'
if ($Profile -eq 'Daily') { $Profile = 'Strata256K' }

$quant = if ($Profile -eq 'IQ3') { 'UD-IQ3_S' } else { 'UD-IQ4_XS' }
$model = Join-Path $PSScriptRoot "models\$quant\Qwen4-35B-A3B-$quant-00001-of-00002.gguf"
$secondShard = $model.Replace('00001-of-00002', '00002-of-00002')
foreach ($file in @($model, $secondShard)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "File missing: $file" }
}

if ($Profile -in @('Strata','StrataQ8','Strata256K')) {
    $binary = Join-Path $PSScriptRoot 'RustingStrata-v1.7.0\rustingstrata.exe'
    $env:STRATA_NVRTC = Join-Path (Split-Path -Parent $binary) 'nvrtc64_130_0.dll'
    $env:Path = (Split-Path -Parent $binary) + [IO.Path]::PathSeparator + $env:Path
    $ctx, $kv, $depth, $chunk, $margin = switch ($Profile) {
        'Strata256K' { '262144', 'q8', '3', '4096', '3584' }
        'StrataQ8' { '8192', 'q8', '3', '2048', '1024' }
        'Strata' { '8192', 'f16', '2', '2048', '1024' }
    }
    $serverArgs = @(
        'serve', '--model', $model, '--addr', "127.0.0.1:$Port",
        '--gpu', '--backend', 'cuda', '--ctx', $ctx, '--parallel', '1',
        '--chunk', $chunk, '--threads', '12', '--kv', $kv, '--mtp', $depth,
        '--vram-margin', $margin, '--cache-ram', '0', '--no-webui', '--mmproj', 'none', '--alias', 'qwen4-local'
    )
    if ($Profile -eq 'Strata256K') {
        $cacheDir = Join-Path $PSScriptRoot 'cache\qwen4-35b-a3b-ud-iq4-xs-q8-256k'
        $serverArgs += @('--slot-save-path', $cacheDir)
    }
} else {
    $binary = Join-Path $PSScriptRoot 'llama.cpp-b13070\llama-server.exe'
    if (-not $PSBoundParameters.ContainsKey('CpuMoeLayers')) {
        $CpuMoeLayers = if ($Profile -eq 'IQ3') { 23 } else { 26 }
    }
    $serverArgs = @(
        '-m', $model, '--no-mmproj', '-c', '8192', '-np', '1', '-fa', 'on', '--jinja',
        '--fit', 'off', '-ngl', '99', '-ncmoe', $CpuMoeLayers, '--load-mode', 'mmap',
        '--lazy-mode', 'on', '-ot', 'per_layer_token_embd=CPU', '--no-cache-prompt',
        '--host', '127.0.0.1', '--port', $Port, '--metrics',
        '--spec-type', 'draft-mtp', '--spec-draft-n-max', '3'
    )
    if ($Profile -eq 'IQ4Cache') {
        $serverArgs += @('--moe-cache-mib', '1024', '--moe-cache-cpu-share', '0.85')
    }
}
if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) { throw "File missing: $binary" }
if ($Profile -eq 'Strata256K' -and -not $NoAutoCache) {
    & (Join-Path $PSScriptRoot 'Start-StrataWithCache.ps1') -Binary $binary -ServerArgs $serverArgs -CacheDir $cacheDir -Port $Port
    exit $LASTEXITCODE
}
& $binary @serverArgs
exit $LASTEXITCODE
