param(
    [ValidateRange(0, 48)]
    [int]$CpuMoeLayers = 36,

    [ValidateRange(0, 8)]
    [int]$MtpDepth = 0
)

$ErrorActionPreference = 'Stop'
$binary = Join-Path $PSScriptRoot 'llama.cpp-b13070\llama-server.exe'
$model = Join-Path $PSScriptRoot 'models\UD-IQ4_XS\Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf'
$secondShard = $model.Replace('00001-of-00002', '00002-of-00002')
foreach ($file in @($binary, $model, $secondShard)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "File missing: $file"
    }
}

$serverArguments = @(
    '-m', $model,
    '--no-mmproj', '-c', '8192', '-np', '1', '-fa', 'on', '--jinja',
    '--fit', 'off', '-ngl', '99', '-ncmoe', $CpuMoeLayers,
    '--load-mode', 'mmap', '--lazy-mode', 'on', '-ot', 'per_layer_token_embd=CPU',
    '--no-cache-prompt',
    '--host', '127.0.0.1', '--port', '8080', '--metrics'
)
if ($MtpDepth -gt 0) {
    $serverArguments += @('--spec-type', 'draft-mtp', '--spec-draft-n-max', $MtpDepth)
} else {
    $serverArguments += @('--spec-type', 'none')
}
& $binary @serverArguments
exit $LASTEXITCODE
