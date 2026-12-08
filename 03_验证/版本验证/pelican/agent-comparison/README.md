# 本地 Qwen4 Agent 绘画测试

三个 Agent 都配置为通过 `127.0.0.1:8080` 调用 `qwen4-local`。Strata 服务的上下文上限为 262144 token。OpenCode 和 Pi 的配置也声明了这个窗口。本次题目只使用短提示词。

在本目录打开 PowerShell，依次运行。现有 Strata 服务需要在线，OpenCode 和 Claude Code 通过 PATH 调用，Pi 固定为项目目录内的 1.8.0。

```powershell
.\Run-PelicanAgent.ps1 -Agent pi -OutputDirectory .\rerun-pi
.\Run-PelicanAgent.ps1 -Agent opencode -OutputDirectory .\rerun-opencode
.\Run-PelicanAgent.ps1 -Agent claude-code -OutputDirectory .\rerun-claude-code
```

如需恢复 Pi 依赖，运行 `npm ci --prefix .\config\pi-runtime --no-audit --no-fund`。可以使用 `-PromptPath` 指向自己的任务。脚本保留 JSONL、标准错误和耗时记录在 `logs`。使用新的输出目录可以保留已有作品。原始作品位于各 Agent 同名目录。浏览器复验可以运行 `.\Test-PelicanBrowser.ps1 -Agent pi`，也可以传 `opencode` 或 `claude-code`。

## 最高思考档复跑

沿用同一个题目，每套 Agent 运行在独立会话。256K 服务只有一个推理槽，请依次执行。

```powershell
.\Run-PelicanAgent.ps1 -Agent pi -MaxEffort
.\Run-PelicanAgent.ps1 -Agent opencode -MaxEffort
.\Run-PelicanAgent.ps1 -Agent claude-code -MaxEffort
```

作品默认写入各自的 max-effort 子目录。logs 里以 max- 开头的文件记录会话、耗时和转发参数。最高思考档通过临时回环转发统一到 Qwen4 的 xhigh，思考预算为 0（不限），并省略单次输出 token 上限。模型自然结束或总上下文耗尽时，服务端仍会结束该次生成。Pi 和 OpenCode 启用自动压缩，Claude Code 配置 262,144 token 自动压缩窗口。

```powershell
.\Test-PelicanBrowser.ps1 -Agent pi -OutputDirectory .\max-effort\pi -LogName max-pi
```

## 换向变量复现

在本目录的 PowerShell 中运行。依次完成三个命令，同一时刻只占用一个模型槽。发布版已经带有本轮原件，新的复现写到 `direction-repro`。

```powershell
foreach ($agent in 'pi','opencode','claude-code') {
    powershell.exe -NoProfile -File .\Run-PelicanAgent.ps1 -Agent $agent -MaxEffort -PromptPath .\direction-variant\prompt.txt -OutputDirectory ".\direction-repro\$agent"
    if ($LASTEXITCODE) { Write-Warning "$agent exited with $LASTEXITCODE" }
}
```

在 Orca 的本地工作区运行浏览器验证。结果和截图写到各 Agent 的输出目录。检查包括内联脚本语法、390 px 布局、动画帧差、暂停及恢复、暂停中换向以及播放中切回。用截图和原始代码进一步检查轮子、踏板和背景方向。

```powershell
foreach ($agent in 'pi','opencode','claude-code') {
    .\Test-PelicanDirection.ps1 -Agent $agent -RunDirectory .\direction-repro
}
```
