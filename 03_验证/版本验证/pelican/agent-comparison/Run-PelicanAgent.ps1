param(
    [Parameter(Mandatory)]
    [ValidateSet('opencode','pi','claude-code')]
    [string]$Agent,

    [string]$PromptPath,

    [string]$OutputDirectory,

    [switch]$MaxEffort
)

$ErrorActionPreference = 'Stop'
$runRoot = $PSScriptRoot
if (!$PromptPath) { $PromptPath = Join-Path $runRoot 'prompt.txt' }
$config = Join-Path $runRoot 'config'
$prompt = [IO.File]::ReadAllText((Resolve-Path -LiteralPath $PromptPath).Path)
if (!$OutputDirectory) {
    $OutputDirectory = Join-Path $runRoot $(if ($MaxEffort) { "max-effort/$Agent" } else { $Agent })
}
$output = [IO.Directory]::CreateDirectory($OutputDirectory).FullName
$runId = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$profileTag = if ($MaxEffort) { "max-" } else { "" }
$log = Join-Path $runRoot "logs/$profileTag$Agent-$runId"
[void][IO.Directory]::CreateDirectory((Split-Path $log))
$timer = [Diagnostics.Stopwatch]::StartNew()

Push-Location -LiteralPath $output
try {
    if ($MaxEffort) {
        $nodePath = (Get-Command node -CommandType Application | Select-Object -First 1).Source
        $relayScript = Join-Path $config 'StrataMaxEffort.cjs'
        $relay = Start-Process -FilePath $nodePath -ArgumentList ('"{0}" "{1}" "{2}"' -f $relayScript, "$log.port", "$log.api.jsonl") -WindowStyle Hidden -PassThru
        $ready = [Diagnostics.Stopwatch]::StartNew()
        while (!(Test-Path -LiteralPath "$log.port")) {
            if ($relay.HasExited -or $ready.Elapsed.TotalSeconds -gt 10) { throw 'The local Strata relay did not start.' }
            Start-Sleep -Milliseconds 100
        }
        $baseUrl = 'http://127.0.0.1:' + [IO.File]::ReadAllText("$log.port")
        $profileDir = [IO.Directory]::CreateDirectory("$log.profile").FullName
    }
    $ErrorActionPreference = 'Continue'
    switch ($Agent) {
        'opencode' {
            $env:OPENCODE_CONFIG = Join-Path $config 'opencode.json'
            $env:OPENCODE_DISABLE_CLAUDE_CODE = '1'
            $env:OPENCODE_DISABLE_PROJECT_CONFIG = '1'
            $env:OPENCODE_DISABLE_MODELS_FETCH = '1'
            $env:XDG_CONFIG_HOME = Join-Path $config 'opencode-home'
            $env:XDG_DATA_HOME = Join-Path $config 'opencode-data'
            $env:XDG_STATE_HOME = Join-Path $config 'opencode-state'
            $env:XDG_CACHE_HOME = Join-Path $config 'opencode-cache'
            $openArgs = @()
            if ($MaxEffort) {
                $env:XDG_CONFIG_HOME = Join-Path $profileDir 'opencode-home'
                $env:XDG_DATA_HOME = Join-Path $profileDir 'opencode-data'
                $env:XDG_STATE_HOME = Join-Path $profileDir 'opencode-state'
                $open = Get-Content -Raw -LiteralPath $env:OPENCODE_CONFIG | ConvertFrom-Json
                $open.provider.strata.options.baseURL = "$baseUrl/v1"
                $model = $open.provider.strata.models.'qwen4-local'
                $model.reasoning = $true
                $model.options.reasoningEffort = 'xhigh'
                $model.options.chat_template_kwargs.enable_thinking = $true
                $model | Add-Member -NotePropertyName variants -NotePropertyValue @{ xhigh = @{ reasoningEffort = 'xhigh' } }
                $open | Add-Member -NotePropertyName compaction -NotePropertyValue @{ auto = $true }
                $env:OPENCODE_CONFIG = Join-Path $profileDir 'opencode.json'
                [IO.File]::WriteAllText($env:OPENCODE_CONFIG, ($open | ConvertTo-Json -Depth 25))
                $openArgs = @('--variant','xhigh','--thinking')
            }
            opencode.cmd run --pure --model strata/qwen4-local --format json @openArgs $prompt 1> "$log.jsonl" 2> "$log.stderr"
        }
        'pi' {
            $env:PI_CODING_AGENT_DIR = Join-Path $config 'pi-home'
            $pi = Join-Path $config 'pi-runtime/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
            $piArgs = @('--thinking','off','--no-session')
            if ($MaxEffort) {
                $piModels = Get-Content -Raw -LiteralPath (Join-Path $env:PI_CODING_AGENT_DIR 'models.json') | ConvertFrom-Json
                $provider = $piModels.providers.strata
                $provider.baseUrl = "$baseUrl/v1"
                $provider.models[0] | Add-Member -NotePropertyName thinkingLevelMap -NotePropertyValue @{ xhigh = 'xhigh'; max = 'xhigh' }
                $provider.models[0] | Add-Member -NotePropertyName samplingParamsByThinkingLevel -NotePropertyValue @{ max = @{ reasoning_effort = 'xhigh' } }
                $env:PI_CODING_AGENT_DIR = [IO.Directory]::CreateDirectory((Join-Path $profileDir 'pi-home')).FullName
                [IO.File]::WriteAllText((Join-Path $env:PI_CODING_AGENT_DIR 'models.json'), ($piModels | ConvertTo-Json -Depth 25))
                '{"compaction":{"enabled":true}}' | Set-Content -Encoding ascii -LiteralPath (Join-Path $env:PI_CODING_AGENT_DIR 'settings.json')
                $piArgs = @('--thinking','max')
            }
            node $pi --model strata/qwen4-local @piArgs --mode json --print --no-extensions --no-mcp --no-skills --no-prompt-templates --no-context-files --no-approve --tools read,write,edit $prompt 1> "$log.jsonl" 2> "$log.stderr"
        }
        'claude-code' {
            $settings = Join-Path $config 'claude-code.json'
            $env:CLAUDE_CONFIG_DIR = Join-Path $config 'claude-home'
            $env:ANTHROPIC_BASE_URL = 'http://127.0.0.1:8080'
            $env:ANTHROPIC_AUTH_TOKEN = 'local'
            Remove-Item Env:ANTHROPIC_API_KEY,Env:CLAUDE_CODE_OAUTH_TOKEN,Env:CLAUDE_CODE_USE_BEDROCK,Env:CLAUDE_CODE_USE_VERTEX,Env:CLAUDE_CODE_USE_FOUNDRY,Env:CLAUDECODE -ErrorAction SilentlyContinue
            $claudeArgs = @('--max-turns','8')
            if ($MaxEffort) {
                $env:CLAUDE_CONFIG_DIR = [IO.Directory]::CreateDirectory((Join-Path $profileDir 'claude-home')).FullName
                $env:CLAUDE_CODE_AUTO_COMPACT_WINDOW = '262144'
                $env:ANTHROPIC_BASE_URL = $baseUrl
                Remove-Item Env:MAX_THINKING_TOKENS,Env:CLAUDE_CODE_MAX_OUTPUT_TOKENS,Env:CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING,Env:DISABLE_AUTO_COMPACT,Env:DISABLE_COMPACT -ErrorAction SilentlyContinue
                $claudeConfig = Get-Content -Raw -LiteralPath $settings | ConvertFrom-Json
                $claudeConfig.env.ANTHROPIC_BASE_URL = $baseUrl
                $claudeConfig.env.PSObject.Properties.Remove('MAX_THINKING_TOKENS')
                $claudeConfig.env.PSObject.Properties.Remove('CLAUDE_CODE_MAX_OUTPUT_TOKENS')
                $claudeConfig.env.PSObject.Properties.Remove('CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING')
                $settings = Join-Path $profileDir 'claude-code.json'
                [IO.File]::WriteAllText($settings, ($claudeConfig | ConvertTo-Json -Depth 15))
                $claudeArgs = @('--effort','max')
            }
            claude.cmd --bare --settings $settings --strict-mcp-config --mcp-config (Join-Path $config 'empty-mcp.json') --model qwen4-local --tools 'Read,Write,Edit' --permission-mode acceptEdits --permission-prompts none --output-format stream-json --verbose @claudeArgs --print $prompt 1> "$log.jsonl" 2> "$log.stderr"
        }
    }
    $code = $LASTEXITCODE
} finally {
    if ($relay -and !$relay.HasExited) { Stop-Process -Id $relay.Id }
    Pop-Location
}
[ordered]@{
    agent = $Agent
    model = 'qwen4-local'
    max_effort = [bool]$MaxEffort
    seconds = [math]::Round($timer.Elapsed.TotalSeconds, 2)
    exit_code = $code
    output_directory = $output
    html_exists = Test-Path -LiteralPath (Join-Path $output 'pelican.html') -PathType Leaf
} | ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath "$log.result.json"
Get-Content -LiteralPath "$log.result.json"
exit $code
