# 本地模型评估

默认档 `Daily` 使用 RustingStrata v1.7.0 CUDA、Qwen4-35B-A3B UD-IQ4_XS、Q8 KV、MTP 深度 3 和单路 262,144 token 上下文。调优数据来自 RTX 4070 12 GB、Core Ultra 7 265KF、32 GB DDR5 主机。 [RustingStrata v1.7.0](https://github.com/RustingStudio/RustingStrata/releases/tag/v1.7.0)

## 日用 256K 快速启动

放好模型和引擎后，在部署目录的上一级运行以下命令。看到启动终端打印的 [slot-cache] ready 事件后即可调用。

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\02_部署\启动Qwen4.ps1" -Profile Daily
~~~

客户端选择 OpenAI 兼容的 Chat Completions。Base URL 为 http://127.0.0.1:8080/v1，模型 ID 为 qwen4-local，上下文为 262,144 token。

[在线首页](https://hlonglin.github.io/local-llm-256k-benchmarks/) · [本地首页](index.html) · [完整中文发布报告](01_产出/发布报告.md) · [原始测速和复现脚本](03_验证/) · [三款 Agent 对照](03_验证/版本验证/pelican/agent-comparison/)

## 复现环境

- 把 RustingStrata v1.7.0 的 Windows x86_64 程序放到 `02_部署/RustingStrata-v1.7.0/rustingstrata.exe`。同目录放 CUDA 13 NVRTC 运行库 `nvrtc64_130_0.dll` 和配套的 NVRTC builtins DLL。本机使用支持该运行库的 NVIDIA 596.49 驱动。 [引擎发布页](https://github.com/RustingStudio/RustingStrata/releases/tag/v1.7.0) · [NVIDIA CUDA 下载](https://developer.nvidia.com/cuda-downloads)
- 把两个同版本的 GGUF 分片放到 `02_部署/models/UD-IQ4_XS/`。程序指向第一片，同目录自动发现第二片。复测 IQ3 档时从同一量化仓库下载 UD-IQ3_S 到对应目录。 [GGUF 固定修订](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/252c8a4e6592fd0e6e9a603f0230eb55eddcbe5c/UD-IQ4_XS)
- 复测 llama.cpp 时，将 `llama-b13070-bin-win-cuda-12.4-x64.zip` 与 `cudart-llama-bin-win-cuda-12.4-x64.zip` 解压后的 `llama-server.exe` 和 DLL 放到 `02_部署/llama.cpp-b13070/`。 [llama.cpp b13070](https://github.com/ggml-org/llama.cpp/releases/tag/b13070)
- Python 测速脚本使用标准库。Agent 还需要 Node.js、已安装的 OpenCode 和 Claude Code，以及按 Agent README 安装的 Pi。Orca 负责浏览器截图和交互复验。 [Agent 启动与验收说明](03_验证/版本验证/pelican/agent-comparison/README.md)

| UD-IQ4_XS 文件 | 字节 | 发布方 SHA-256 |
|---|---:|---|
| `Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf` | 20,516,282,464 | `9ac1d6d207656af457571f7acd06896f0af1a71c40cd14ea1c99d2c1d2bd1832` |
| `Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf` | 11,520,258,240 | `419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4` |

公开归档包括测量结果、逐帧 CSV、服务日志、合成提示、作品和复现脚本。发布版的 Agent CLI JSONL 保留结构化工具事件、用量和结束状态，写入工具保留内容哈希，原始 HTML 可独立核对。机器路径、会话配置、流式思考正文、模型文件、二进制和槽位快照留在本地。

## 启动与回退

在此项目目录运行启动命令。切换配置前先停止占用 8080 端口的这套服务。

~~~powershell
& '.\02_部署\启动Qwen4.ps1'
~~~

OpenAI Chat Completions 客户端使用 base URL `http://127.0.0.1:8080/v1` 和模型 ID `qwen4-local`。可用以下命令核对服务和模型列表。
~~~powershell
Invoke-RestMethod http://127.0.0.1:8080/health
(Invoke-RestMethod http://127.0.0.1:8080/v1/models).data | Select-Object id
~~~
启动脚本加上 `-Profile StrataQ8` 可切回 8K Q8 KV、MTP 深度 3。加上 `-Profile Strata` 使用 8K f16 KV、MTP 深度 2。这两档的模型 ID 都是 `qwen4-local`。加上 `-Profile IQ4` 可回退到 llama.cpp b13070 的 4-bit、26 层 CPU MoE、MTP 深度 3，客户端需使用该档 `/v1/models` 返回的模型 ID。

## 256K 长上下文档

无参数启动与 `-Profile Strata256K` 均使用 4,096 token 预填充分块和 `--vram-margin 3584`。接口模型 ID 为 `qwen4-local`。输入和输出共用上下文窗口，提交长提示时需给生成留出空间。

~~~powershell
& '.\02_部署\启动Qwen4.ps1' -Profile Strata256K
~~~

服务就绪后，在另一个终端运行近满窗复测。脚本用服务端分词器校准合成台账，在约 1%、50%、99% 的位置各放置一个校验码，并对流式回复逐项检查。

~~~powershell
python '.\03_验证\版本验证\long_context_bench.py' --output '.\03_验证\版本验证\256k-复测.json'
~~~

测冷请求时，用 `& '.\02_部署\启动Qwen4.ps1' -NoAutoCache` 启动一个新服务，再运行上面的测试。

### 保存和恢复 256K 磁盘缓存

`Daily` 和 `Strata256K` 默认自动保存和恢复槽位 `0`。每隔约半秒检查一次，检测到有新回复完成且槽位空闲时保存。默认端口的快照是 `02_部署/cache/qwen4-35b-a3b-ud-iq4-xs-q8-256k/auto-slot0-8080.bin`。各端口保留最近一次写完的槽位状态。写入过程中，上次成功的快照仍可用，新请求可能等待槽位写完。停止服务前，可等终端出现 `[slot-cache]` 的 `saved` 事件，确认本轮已写完。

同一端口重启时，启动脚本在模型加载后尝试恢复快照。等终端出现 `[slot-cache]` 的 `ready` 事件再发送聊天请求。后端的 `/health` 可能更早返回 `ok`，此时先到的请求可能占用槽位。缺少快照时正常启动，恢复失败会记录 `restore-failed`。客户端应照常发送系统提示、工具定义和历史消息，相同的 token 前缀才能复用。使用 `-NoAutoCache` 可跳过自动保存和恢复。

自动实测使用 261,627 个输入 token。PID 27988 在预热请求后自动保存 **6.58 GiB** 快照，写入耗时 **5.81 秒**。重启后的 PID 33540 在 **8.77 秒**时加载好模型，自动恢复耗时 **5.08 秒**，启动到就绪合计 **14.28 秒**。提交相同请求到首字耗时 **1.12 秒**，复用 **261,622 / 261,627** 个输入 token，三处校验码均答对。首次预热复用了已有的合成台账快照。实测重启了服务进程，Windows 文件缓存仍可能有部分数据。 [首次自动保存](03_验证/版本验证/磁盘缓存256K/auto-first.log) · [重启日志](03_验证/版本验证/磁盘缓存256K/auto-restart.log) · [恢复请求](03_验证/版本验证/磁盘缓存256K/auto-restored.json)

需要单独保留某条会话时，可手动保存一份具名快照。在切换会话或停止服务前运行以下命令。

~~~powershell
$body = @{ filename = 'my-session.bin' } | ConvertTo-Json -Compress
Invoke-RestMethod 'http://127.0.0.1:8080/slots/0?action=save' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 120
~~~

用同一模型、同一 256K 档重启，等 `/health` 就绪后，在发送聊天请求前恢复快照。

~~~powershell
$body = @{ filename = 'my-session.bin' } | ConvertTo-Json -Compress
Invoke-RestMethod 'http://127.0.0.1:8080/slots/0?action=restore' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 120
~~~

先前的手动测试使用同一份 261,627 token 的输入。冷请求首字耗时 **305.25 秒**。进程 396 写入快照后退出，新进程 29556 从快照恢复耗时 **5.22 秒**，随后提交请求到首字耗时 **1.08 秒**。模型已就绪时，两段耗时合计 **6.30 秒**。重启日志中，从监听端口到模型加载完毕约 **9 秒**。恢复后命中 **261,622 / 261,627** 个输入 token，三处校验码均答对。快照大小为 **6.58 GiB**，保存耗时 **6.43 秒**。 [冷请求](03_验证/版本验证/磁盘缓存256K/cold.json) · [保存](03_验证/版本验证/磁盘缓存256K/save.json) · [重启 PID](03_验证/版本验证/磁盘缓存256K/restart.json) · [恢复请求](03_验证/版本验证/磁盘缓存256K/restored.json)

可在本地生成一份合成快照再复测。先运行一次近满窗脚本，然后在槽位空闲时通过上面的手动保存接口写出 `bench-near-full-20261208.bin`。下面的命令会先恢复快照，再发送同一合成请求。

~~~powershell
python '.\03_验证\版本验证\long_context_bench.py' --restore-snapshot 'bench-near-full-20261208.bin' --output '.\03_验证\版本验证\磁盘缓存256K\恢复复测.json'
~~~

### 鹈鹕骑自行车测试

256K 默认档收到单句提示 `Generate an SVG of a pelican riding a bicycle`，关闭思考、温度为 0，一轮生成 **4,863 token**。首字 **1.38 秒**，总耗时 **72.18 秒**，生成速度 **68.69 token/s**。原始 SVG 可渲染，画出了戴红色头盔的鹈鹕、可辨认的喉囊，以及带辐条、链条和脚踏的自行车。测试完成后，自动快照更新为这次短会话。 [提示词来源](https://simonwillison.net/2025/Nov/18/gemini-3/) · [原始 SVG](03_验证/版本验证/pelican/pelican.svg) · [PNG](03_验证/版本验证/pelican/pelican.png) · [原始回复](03_验证/版本验证/pelican/reply.txt) · [测速数据](03_验证/版本验证/pelican/result.json)

## 256K 调优实测

同一 262,144 token 窗口分别测试四组参数。每组单轮输入 32,762 token，缓存命中为 0，三处校验码均答对，生成 38 token。显存数据包含桌面和后台进程。

| 分块 / 显存预留参数 | 首段输出 | 预填充速度 | 最低空闲显存 | 原始结果 |
|---|---:|---:|---:|---|
| 2,048 / 2,560 | 29.53 秒 | 1,110.73 token/s | 1,572 MiB | [JSON](03_验证/版本验证/tune256-q8-c2048-m2560.json) |
| 2,048 / 3,584 | 31.79 秒 | 1,031.72 token/s | 2,642 MiB | [JSON](03_验证/版本验证/tune256-q8-c2048-m3584.json) |
| 1,024 / 3,328 | 41.77 秒 | 785.03 token/s | 2,373 MiB | [JSON](03_验证/版本验证/tune256-q8-c1024-m3328.json) |
| 4,096 / 3,584（默认） | **24.15 秒** | **1,359.03 token/s** | **2,650 MiB** | [JSON](03_验证/版本验证/tune256-q8-c4096-m3584.json) |

近满窗复测使用同一份台账。旧档和新档各跑一轮，均处理 **261,627 输入 token（窗口的 99.80%）**，缓存命中为 0，三处校验码全部答对，生成 38 token 后正常结束。

| 分块 / 显存预留参数 | 首段输出 | 整轮 | 预填充 | 生成 | 最低空闲显存 | 最低可用系统内存 |
|---|---:|---:|---:|---:|---:|---:|
| 2,048 / 2,560 | 363.45 秒 | 364.32 秒 | 720.48 token/s | 43.87 token/s | 1,524 MiB | 6.31 GiB |
| 4,096 / 3,584（默认） | **308.07 秒** | **308.88 秒** | **850.15 token/s** | **47.01 token/s** | **3,543 MiB** | 4.65 GiB |

新档这轮整轮少用 55.44 秒，最低空闲显存多 2,019 MiB。资源取整机采样最低值，生成速度来自 38 token 的短回复。 [旧档原始结果](03_验证/版本验证/256k-q8-near-full.json) · [新档原始结果](03_验证/版本验证/daily256-tuned-near-full.json) · [新档服务日志](03_验证/版本验证/daily256-tuned.stderr.log)

### 桌面显示

Core Ultra 7 265KF 无核显。本机的两台物理显示器由 RTX 4070 驱动，ToDesk、Oray 和 MuMu 显示适配器是虚拟设备。若要用另一块 GPU 驱动显示器，需要换用带核显的处理器，或加装一块可驱动显示器的显卡，并把显示线接到对应的输出。当前配置通过增加显存预留给桌面留出空间，长提示预填充时桌面和推理仍共用 RTX 4070 的算力。 [Intel 无核显处理器列表](https://www.intel.cn/content/www/cn/zh/support/articles/000027144/processors/intel-core-processors.html)

### 256K 桌面流畅度实测

主屏为 2560×1440、200 Hz。桌面探针持续绘制一个可见小窗口，记录相邻两次 Windows 桌面合成同步完成的间隔。空载时模型已加载，采样 45 秒。各推理配置用同一份合成台账各跑一轮，处理 261,627 个输入 token（窗口的 99.80%），缓存命中为 0，三处校验码均答对，输出 38 token。预填充区间用服务端预填充耗时和客户端首字时刻对齐。

| 配置 | P50 | P95 | P99 | 最长帧 | >16.7 ms（次 / 次每分钟） | >33.3 ms（次） | 首字 | 预填充 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 空载 | 4.99 ms | 5.36 ms | 5.74 ms | 7.80 ms | 0 / 0 | 0 | — | — |
| 默认 4,096 分块 | 4.99 ms | 5.41 ms | 5.82 ms | 27.04 ms | 3 / 0.60 | 0 | 298.38 秒 | 877.71 token/s |
| 4,096 分块，GPU BelowNormal | 4.99 ms | 5.40 ms | 5.88 ms | 23.64 ms | 3 / 0.61 | 0 | 297.61 秒 | 879.93 token/s |
| 2,048 分块 | 4.99 ms | 5.43 ms | 5.90 ms | 38.06 ms | 5 / 0.86 | 4 | 350.50 秒 | 747.05 token/s |
| 4,096 分块，CPU BelowNormal | 4.99 ms | 5.51 ms | 6.12 ms | 37.71 ms | 9 / 1.67 | 2 | 323.96 秒 | 808.31 token/s |

默认档在约 5 分钟预填充期间出现三次 20–27 ms 的停顿。各组最长帧均小于 50 ms。降低 GPU 优先级后，超过 16.7 ms 的次数相同。缩小分块和降低 CPU 优先级均增加了长帧频率和首字等待。默认使用 4,096 分块、3,584 MiB 显存预留、正常 CPU 和 GPU 优先级。探针反映桌面合成节奏，实际应用的滚动、输入和多屏交互延迟需要在对应应用里测量。每组仅测一轮，偶发长帧会受后台负载影响。 [测试汇总](03_验证/版本验证/桌面256K/summary.json) · [空载帧数据](03_验证/版本验证/桌面256K/baseline-idle.csv) · [默认档帧数据](03_验证/版本验证/桌面256K/baseline.csv)

复测时先用 `-NoAutoCache` 启动新的 256K 服务以清空提示词缓存，再在当前桌面会话运行以下命令。输出文件名需未被使用。

~~~powershell
python '.\03_验证\版本验证\desktop_context_bench.py' '.\03_验证\版本验证\桌面256K\复测.json' --idle-seconds 45
python '.\03_验证\版本验证\desktop_summary.py' '.\03_验证\版本验证\桌面256K\复测-idle.csv' '.\03_验证\版本验证\桌面256K\复测.json'
~~~

## 8K 流式 API 历史实测

三档依次独占显卡，使用同一套 UD-IQ4_XS 权重和同一编码请求。每档预热一轮，计时三轮，每个正式请求消耗 4,104 输入 token、生成 512 输出 token，缓存命中为 0。表中耗时和生成速度为三轮中位数，资源为采样最低值。

| 配置 | 首字 | 整轮 | 生成速度 | 空闲显存 | 可用内存 | 原始数据 |
|---|---:|---:|---:|---:|---:|---|
| RustingStrata Q8 KV / MTP 3 | 2.80 秒 | **7.20 秒** | **118.49 token/s** | 895 MiB | 9.54 GiB | [JSON](03_验证/版本验证/chat-strataq8.json) |
| RustingStrata f16 KV / MTP 2 | **2.76 秒** | 7.40 秒 | 114.92 token/s | 888 MiB | 9.63 GiB | [JSON](03_验证/版本验证/chat-strata.json) |
| llama.cpp IQ4 / 26 层 CPU / MTP 3 | 8.40 秒 | 15.17 秒 | 75.44 token/s | 1,823 MiB | 0.84 GiB | [JSON](03_验证/版本验证/chat-iq4.json) |

8K Q8 档三轮分别为 118.75、115.30、118.49 token/s。将提示处理也计入，客户端端到端中位数为 71.12 token/s。f16 档首字中位数少 0.04 秒，Q8 档整轮中位数少 0.20 秒，均来自这一组请求。资源采样包含后台进程。

RustingStrata 的独立内置测试使用 4,086 输入 token、512 输出 token、三轮重复。Q8 档平均 114.1 token/s，范围 107.4–121.6。f16 档平均 91.3 token/s，范围 80.4–108.0。 [Q8 内置测速](03_验证/版本验证/strata-q8-mtp3-retest.json) · [f16 内置测速](03_验证/版本验证/strata-f16-mtp2-retest.json) · [llama.cpp 历史基线与调优](03_验证/llama.cpp调优/调优实测.md)

## 验收与复测

256K 默认档和历史 8K 测试的三档均通过小型 Python 修复任务的四项行为断言，以及空字符串工具参数、临时文件中的文本移除、工具结果回传后回复 `DONE`。真实仓库的六项任务待选定仓库后执行。 [256K 默认档验收](03_验证/版本验证/daily256-tuned-quality.json) · [8K 日用档验收](03_验证/版本验证/daily-quality.json) · [仓库任务与记录表](03_验证/任务与记录表.md) · [增强优化评估方案](01_产出/增强优化评估方案.md)

服务就绪后可在另一个终端复跑。

~~~powershell
python '.\03_验证\版本验证\verify.py'
python '.\03_验证\版本验证\chat_bench.py' --output '.\03_验证\版本验证\再次复测.json'
~~~
