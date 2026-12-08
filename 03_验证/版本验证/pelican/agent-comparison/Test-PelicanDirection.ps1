[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('pi','opencode','claude-code')]
    [string]$Agent,

    [string]$RunDirectory = (Join-Path $PSScriptRoot 'direction-variant')
)

$ErrorActionPreference = 'Stop'
$artifactDirectory = Join-Path $RunDirectory $Agent
$file = (Resolve-Path -LiteralPath (Join-Path $artifactDirectory 'pelican.html')).Path
$url = ([Uri]$file).AbsoluteUri
$orca = if ($env:ORCA_CLI_COMMAND) { $env:ORCA_CLI_COMMAND } else { 'orca' }
$body = [IO.File]::ReadAllText($file)
$scripts = @([regex]::Matches($body, '(?is)<script\b[^>]*>(.*?)</script>'))
$syntax = @(foreach ($script in $scripts) {
    $prior = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $diagnostics = @($script.Groups[1].Value | node --input-type=module --check 2>&1 | ForEach-Object { "$_" })
        [ordered]@{ ok = $LASTEXITCODE -eq 0; diagnostics = $diagnostics }
    } finally {
        $ErrorActionPreference = $prior
    }
})

function Invoke-Orca {
    param([string[]]$Arguments)
    $response = & $orca @Arguments --json | ConvertFrom-Json
    if (!$response.ok) { throw ($response | ConvertTo-Json -Depth 8 -Compress) }
    $response.result
}

$expression = @'
(()=> {
  const scene = document.querySelector('svg,canvas');
  const elements = scene ? [scene,...scene.querySelectorAll('*')] : [];
  const rider = document.getElementById('rider');
  const riderStyle = rider && getComputedStyle(rider);
  const riderMatrix = rider?.getScreenCTM?.();
  const signature = elements.map(el => {
    if (el instanceof HTMLCanvasElement) return el.toDataURL();
    const style = getComputedStyle(el);
    const attributes = [...el.attributes].map(a => [a.name,a.value]);
    return [attributes,style.transform,style.translate,style.scale,
      style.rotate,style.strokeDashoffset,style.opacity];
  });
  let hash = 0;
  for (const char of JSON.stringify(signature)) hash = (hash * 31 + char.charCodeAt(0)) | 0;
  const control = id => {
    const el = document.getElementById(id);
    return el && { tag:el.tagName, text:el.textContent.trim(),
      label:el.getAttribute('aria-label'), pressed:el.getAttribute('aria-pressed') };
  };
  return { url:location.href, hash, viewport:innerWidth,
    scroll:document.documentElement.scrollWidth, graphics:elements.length > 0,
    rider: rider && { tag:rider.tagName, transform:rider.getAttribute('transform'),
      cssTransform:riderStyle.transform, cssScale:riderStyle.scale,
      screenMatrix:riderMatrix && [riderMatrix.a,riderMatrix.b,riderMatrix.c,riderMatrix.d] },
    pause:control('pause'), reverse:control('reverse'),
    external:performance.getEntriesByType('resource').filter(r=>/^https?:/.test(r.name)).map(r=>r.name) };
})()
'@

$page = (Invoke-Orca @('tab','create','--url',$url)).browserPageId
try {
    $reload = Invoke-Orca @('reload','--page',$page,'--expect-url',$url)
    Invoke-Orca @('viewport','--page',$page,'--width','390','--height','680','--scale','1','--mobile') | Out-Null
    function Measure-Scene {
        $value = (Invoke-Orca @('eval','--page',$page,'--expression',$expression)).result
        if ($value -is [string]) { $value = $value | ConvertFrom-Json }
        if ($value.url -cne $url) { throw "Unexpected page URL: $($value.url)" }
        $value
    }
    function Measure-Pair {
        $first = Measure-Scene
        Start-Sleep -Milliseconds 240
        $second = Measure-Scene
        [ordered]@{ first = $first; second = $second; moves = $first.hash -ne $second.hash }
    }
    function Click-Control([string]$Id) {
        $result = Invoke-Orca @('click','--page',$page,'--selector',"#$Id",'--expect-url',$url)
        $result.effects.consoleErrors
    }
    function Save-Scene([string]$Name) {
        $shot = Invoke-Orca @('screenshot','--page',$page)
        Copy-Item -LiteralPath $shot.path -Destination (Join-Path $artifactDirectory $Name)
    }
    $errors = @($reload.effects.consoleErrors | Where-Object { $_ })
    $initial = Measure-Pair
    $paused = $null
    $flippedPaused = $null
    $resumed = $null
    $back = $null
    if ($initial.first.pause) {
        $errors += @(Click-Control 'pause' | Where-Object { $_ })
        $paused = Measure-Pair
    }
    Save-Scene 'initial.png'
    if ($initial.first.reverse) {
        $errors += @(Click-Control 'reverse' | Where-Object { $_ })
        $flippedPaused = Measure-Pair
        Save-Scene 'reversed.png'
    }
    if ($paused) {
        $errors += @(Click-Control 'pause' | Where-Object { $_ })
        $resumed = Measure-Pair
    }
    if ($flippedPaused) {
        $errors += @(Click-Control 'reverse' | Where-Object { $_ })
        $back = Measure-Pair
    }
    $states = @($initial,$paused,$flippedPaused,$resumed,$back) | Where-Object { $_ }
    $external = @($states | ForEach-Object { $_.second.external } | Sort-Object -Unique)
    foreach ($state in $states) {
        $state.first.PSObject.Properties.Remove('url')
        $state.second.PSObject.Properties.Remove('url')
    }
    $result = [ordered]@{
        agent = $Agent
        file = 'pelican.html'
        sha256 = (Get-FileHash -LiteralPath $file).Hash
        characters = $body.Length
        bytes = (Get-Item -LiteralPath $file).Length
        script_syntax = $syntax
        console_errors = $errors
        external = $external
        checks = [ordered]@{
            within_9500 = $body.Length -lt 9500
            no_horizontal_overflow = $initial.first.viewport -eq 390 -and $initial.first.scroll -le 390
            starts_animating = $initial.moves
            pauses_and_resumes = $initial.moves -and $paused -and !$paused.moves -and $resumed.moves
            reverse_toggles_aria = $initial.first.reverse.pressed -eq 'false' -and $flippedPaused.first.reverse.pressed -eq 'true' -and $back.first.reverse.pressed -eq 'false'
            reverse_updates_while_paused = $paused -and $flippedPaused -and !$paused.moves -and !$flippedPaused.moves -and $paused.second.hash -ne $flippedPaused.second.hash
            switches_back_while_moving = $resumed.moves -and $back.moves -and $back.first.reverse.pressed -eq 'false'
        }
        initial = $initial
        paused = $paused
        reversed_while_paused = $flippedPaused
        resumed_reversed = $resumed
        switched_back = $back
    }
    $result | ConvertTo-Json -Depth 16 | Tee-Object -FilePath (Join-Path $artifactDirectory 'browser.json')
} finally {
    Invoke-Orca @('tab','close','--page',$page) | Out-Null
}
