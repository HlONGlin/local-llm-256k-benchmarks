[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('pi','opencode','claude-code')]
    [string]$Agent,
    [string]$OutputDirectory,
    [string]$LogName
)
$ErrorActionPreference='Stop'
$r=$PSScriptRoot
if (!$OutputDirectory) { $OutputDirectory = Join-Path $r $Agent }
if (!$LogName) { $LogName = $Agent }
$p=Join-Path $OutputDirectory "pelican.html"
$file=(Resolve-Path -LiteralPath $p).Path
$url=([Uri]$file).AbsoluteUri
$checksum=(Get-FileHash -LiteralPath $file).Hash
$orca=$env:ORCA_CLI_COMMAND
function Invoke-Orca {
    param([string[]]$Arguments)
    $response = & $orca @Arguments --json | ConvertFrom-Json
    if (!$response.ok) { throw ($response | ConvertTo-Json -Depth 8 -Compress) }
    $response.result
}
$page=(Invoke-Orca @('tab','create','--url',$url)).browserPageId
Invoke-Orca @('viewport','--page',$page,'--width','390','--height','600','--scale','1','--mobile') | Out-Null
$expression = '(() => { const all=[...document.querySelectorAll(''body *:not(style):not(script)'')]; const sig=all.map(e=>{if(e instanceof HTMLCanvasElement)return e.toDataURL();const s=getComputedStyle(e);return [e.getAttribute(''transform''),e.getAttribute(''d''),e.getAttribute(''cx''),e.getAttribute(''cy''),e.getAttribute(''x''),e.getAttribute(''y''),s.transform,s.strokeDashoffset,s.opacity,getComputedStyle(e,''::before'').transform,getComputedStyle(e,''::after'').transform]}); const b=document.querySelector(''button''); const hash=x=>{let h=0;for(const c of JSON.stringify(x)) h=(h*31+c.charCodeAt(0))|0;return h};return {url:location.href,title:document.title,width:innerWidth,scroll:document.documentElement.scrollWidth,graphics:document.querySelectorAll(''svg,canvas'').length,cssAnimations:document.getAnimations().filter(a=>a instanceof CSSAnimation).length,hash:hash(sig),road:document.querySelector(''.road'') ? getComputedStyle(document.querySelector(''.road''),''::before'').transform : null,parts:all.map((e,i)=>[e.id||e.getAttribute(''class'')||e.localName,hash(sig[i])]),button:b?.textContent.trim(),pressed:b?.getAttribute(''aria-pressed''),external:performance.getEntriesByType(''resource'').filter(r=>/^https?:/.test(r.name)).map(r=>r.name)};})()'
function Measure-Scene {
    $value = (Invoke-Orca @('eval','--page',$page,'--expression',$expression)).result
    if ($value -is [string]) { return $value | ConvertFrom-Json }
    $value
}
$a=Measure-Scene
if ($a.url -cne $url) { throw "Expected $url, browser loaded $($a.url)" }
Start-Sleep -Milliseconds 240
$b=Measure-Scene
$changed=@(for($i=0;$i -lt $a.parts.Count;$i++){if($a.parts[$i][1] -ne $b.parts[$i][1]){$a.parts[$i][0]}})
Invoke-Orca @('click','--page',$page,'--selector','button','--expect-url',$url) | Out-Null
$c=Measure-Scene
Start-Sleep -Milliseconds 240
$d=Measure-Scene
Invoke-Orca @('click','--page',$page,'--selector','button','--expect-url',$url) | Out-Null
$e=Measure-Scene
Start-Sleep -Milliseconds 240
$f=Measure-Scene
$console=Invoke-Orca @('console','--page',$page,'--limit','25')
$shot=Invoke-Orca @('screenshot','--page',$page)
$result=[ordered]@{agent=$Agent;file=$file;sha256=$checksum;url=$a.url;page=$page;title=$a.title;width=$a.width;scroll_width=$a.scroll;graphics=$a.graphics;moves=$a.hash -ne $b.hash;changed=$changed;paused=$c.hash -eq $d.hash;resumes=$e.hash -ne $f.hash;controls=@($a.button,$c.button,$e.button);external=$a.external;console=$console;screenshot=$shot}
$result | ConvertTo-Json -Depth 10 | Tee-Object -FilePath (Join-Path $r "logs/$LogName-browser.json")
