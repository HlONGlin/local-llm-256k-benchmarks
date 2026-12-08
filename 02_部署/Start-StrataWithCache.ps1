param(
    [string]$Binary,
    [string[]]$ServerArgs,
    [string]$CacheDir,
    [int]$Port
)

$ErrorActionPreference = 'Stop'
$baseUrl = "http://127.0.0.1:$Port"
$filename = "auto-slot0-$Port.bin"
$snapshot = Join-Path $CacheDir $filename
$body = @{ filename = $filename } | ConvertTo-Json -Compress

function Get-CacheMetrics {
    $metrics = (Invoke-WebRequest "$baseUrl/metrics" -UseBasicParsing -TimeoutSec 3).Content
    if ($metrics -notmatch '(?m)^strata_requests_total (\d+)\r?$') {
        throw 'Missing Strata request counter'
    }
    $requests = [long]$Matches[1]
    [pscustomobject]@{
        Requests = $requests
        Ready = $metrics -match '(?m)^strata_up 1\r?$'
        Idle = $metrics -match '(?m)^strata_waiting 0\r?$'
    }
}

function Invoke-CacheAction([string]$Action) {
    Invoke-RestMethod "$baseUrl/slots/0?action=$Action" -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 120
}

function Write-CacheEvent([string]$Action, $Details) {
    $event = @{
        at = [DateTimeOffset]::Now.ToString('o')
        pid = $server.Id
        action = $Action
        details = $Details
    }
    Write-Output ('[slot-cache] ' + ($event | ConvertTo-Json -Compress -Depth 5))
}

$listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
if ($listeners.GetActiveTcpListeners().Port -contains $Port) {
    throw "Port $Port is already in use"
}

$startInfo = [Diagnostics.ProcessStartInfo]::new($Binary)
$startInfo.Arguments = ($ServerArgs | ForEach-Object { '"' + $_ + '"' }) -join ' '
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$clock = [Diagnostics.Stopwatch]::StartNew()
$server = [Diagnostics.Process]::Start($startInfo)
try {
    Write-CacheEvent 'started' @{ port = $Port; snapshot = $filename }
    while (-not $server.HasExited) {
        try {
            $status = Get-CacheMetrics
            if ($status.Ready) { break }
        } catch {
            # The server may still be binding the port or loading the model.
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $server.HasExited) {
        $modelReadyMs = $clock.ElapsedMilliseconds
        $listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen
        if ($listener.OwningProcess -ne $server.Id) { throw "Unexpected listener on port $Port" }
        $model = (Invoke-RestMethod "$baseUrl/v1/models" -TimeoutSec 5).data[0]
        if ($model.id -ne 'qwen4-local' -or $model.meta.n_ctx -ne 262144) {
            throw 'Expected the 256K qwen4-local profile'
        }

        if (Test-Path -LiteralPath $snapshot -PathType Leaf) {
            $status = Get-CacheMetrics
            if ($status.Idle -and $status.Requests -eq 0) {
                try {
                    Write-CacheEvent 'restored' (Invoke-CacheAction 'restore')
                } catch {
                    Write-CacheEvent 'restore-failed' $_.Exception.Message
                }
            } else {
                Write-CacheEvent 'restore-skipped' 'A request already reached the model during startup'
            }
        } else {
            Write-CacheEvent 'no-snapshot' $filename
        }
        Write-CacheEvent 'ready' @{ model_ready_ms = $modelReadyMs; startup_ms = $clock.ElapsedMilliseconds }

        $savedRequests = 0
        while (-not $server.HasExited) {
            Start-Sleep -Milliseconds 500
            if ($server.HasExited) { break }
            try {
                $status = Get-CacheMetrics
                if ($status.Ready -and $status.Idle -and $status.Requests -gt $savedRequests) {
                    $save = Invoke-CacheAction 'save'
                    $savedRequests = $status.Requests
                    Write-CacheEvent 'saved' @{ requests = $savedRequests; snapshot = $save }
                }
            } catch {
                if ($server.HasExited) { break }
                Write-CacheEvent 'save-retry' $_.Exception.Message
                # Recheck the idle slot and request counter before retrying.
                $retryAt = $clock.ElapsedMilliseconds + 5000
                while (-not $server.HasExited -and $clock.ElapsedMilliseconds -lt $retryAt) {
                    Start-Sleep -Milliseconds 500
                }
            }
        }
    }
    $global:LASTEXITCODE = $server.ExitCode
} finally {
    if (-not $server.HasExited) {
        $server.Kill()
        $server.WaitForExit()
    }
    $server.Dispose()
}
