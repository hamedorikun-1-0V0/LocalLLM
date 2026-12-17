# LocalLLM

在 12GB 显卡 + 32GB 内存的 Windows 电脑上本地运行 Qwen4-35B-A3B（MoE）的一套改造：

- 给 [ExLlamaV3](https://github.com/turboderp-org/exllamav3) 和 [TabbyAPI](https://github.com/theroyallab/tabbyAPI) 打的补丁，覆盖 CPU/GPU 混合 MoE、投机解码与独立 65K 4-bit 无损草稿提案头（v2 补齐全部 33 控制符 + 1024 行动态上下文 OOV 环）、严格无损 `BurstEdit` 代码爆发状态机、单 Warp 融合最大耦合验证核（`EXL3_MC_FAST`）、融合 MoE 换槽传输/着陆/零分配规划 C++ 全栈（`EXL3_MOE_PROMO_FAST`）、64 MiB 默认流式词表 RAM 缓存（`EXL3_EMBED_CACHE_MB`）、自适应单 Warp `GDN V_SPLIT=8/16` 核、运行期 LoRA（含 CUDA Graph 热插拔与 Win10 防 TDR 拆弹）、256K～512K 长上下文矢量化 QSA 与异步锁页 GDN 快照、非严格前缀缓存拼接（RelayCaching）、弹性借显存 16K 巨块预填与缓冲归还、Win32 无缓冲模型加载、自适应动态换槽，以及 Windows WDDM 显存后备 Commit 释放（省约 `9.8 GiB` 系统提交）、三源真值驻留预订与 `SpillGuard` 安全扩容
- 一个托盘程序和 [llama-swap](https://github.com/mostlygeek/llama-swap) 配置：平时不占显存，收到请求自动加载，闲置自动卸载

> Unofficial patches for ExLlamaV3 and TabbyAPI, tuned for running large MoE models on a single 12 GB GPU under Windows. Not affiliated with the upstream projects — please do not report issues from this patch set upstream.

改了什么、每个开关的作用、实测数字以及尝试过但未采用的避坑清单，见 **[FEATURES.md](FEATURES.md)**。

作者机器上的参考速度（RTX 4070 Ti 12GB、i5-14600KF、32GB DDR4，PCIe 4.0 x16；主力档为正常 `T=1.0, top_p=0.95, top_k=20`、完整自然思考、100% 严格无损实测）：

| 档位 | 上下文与显存 / 内存 | 实测表现 |
| --- | --- | --- |
| 旗舰原精（`qwen4-dflash`） | 256K，`8,6` KV，101 席 GPU 热专家（`split=155`），余约 `1.0～1.5G` 物理显存，S2 后进程 `PrivateCommit` 仅约 `5.5G` | 正常 `T=1.0` 短文常规均速 **128.7 T/s**（单轮 **`18.93 ms/r`**，较 v0.3.2 净降 `-10.28%`，中文思考峰值 **`158.4 T/s`**，真实 HTTP 中文思考 **`137.3 T/s`** / 多轮代码重构 **`130.8 T/s`**；代码重构 `BurstEdit H=15` 单轮压至 **`31.35 ms/r`**，单趟峰值 **207.7～221.7 T/s**）；38K 长文单轮 **`21.45 ms/r`**（`-14.9%`），69K 稳态 **104.4 T/s**（预填 **3,244～3,780 T/s**），零共享内存溢出 |
| 512K 超长文档（`qwen4-dflash-512k`） | 512K，`4,4` KV（满窗 2.81G 锁页） | >=48K 自动借显存走 16K 巨块预填（约 3,100～3,400 T/s，缓冲归还提速 7.57×），修改 System Prompt 走 RelayCaching 提速 18× |
| 游戏共存（`qwen4-eco`） | 128K，约 6.5G 显存 / 7.8G 内存 | 约 33～40 T/s |
| 极限双省（`qwen4-mini`） | 128K，约 5.6G 显存 / 5.5G 内存 | 约 21 T/s |

---

## 目录

```
patches/exllamav3.patch     ExLlamaV3 补丁
patches/tabbyAPI.patch      TabbyAPI 补丁
setup.ps1                   拉取上游源码、打补丁、生成配置
build_exllamav3.ps1         编译 ExLlamaV3
llama-swap.example.yaml     llama-swap 配置模板（7 个公开可运行档位）
tabby_config.example.yml    TabbyAPI 配置模板
LocalLLM_Tray.ps1           托盘程序
本地LLM开关.vbs              无窗口启动托盘
run_tabby_managed.py        TabbyAPI 启动包装（内存检查 + 前缀预热）
stop_tabby_graceful.py      卸载模型后再结束进程
warm_start_prompts.json     前缀预热内容
```

## 补丁基于的上游版本

| 项目 | 基线提交 |
| --- | --- |
| ExLlamaV3 | [`e900f844`](https://github.com/turboderp-org/exllamav3/commit/e900f844f13616e818d686e6703232f64e9fdde9)（dev 分支，v1.7.1 之后；已挑选合入至上游最新多项无损修复、CUDA Graph 运行期 LoRA 与优化） |
| TabbyAPI | [`9c601088`](https://github.com/theroyallab/tabbyAPI/commit/9c601088440e225979cc217473a767878beb024b)（main 分支，并合入 PR `#526` 运行期 LoRA 端点） |

补丁要打在这两个提交上。上游更新后不保证还能直接打上去。

## 安装

需要：Windows 10/11、NVIDIA 显卡（RTX 30 / 40 / 50 系，驱动支持 CUDA 13）、Python 3.12、Git、[llama-swap](https://github.com/mostlygeek/llama-swap)（`scoop install llama-swap`，或者把 `llama-swap.exe` 放到本目录）。

```powershell
git clone https://github.com/hamedorikun-1-0V0/LocalLLM.git
cd LocalLLM

# 1. 拉上游源码、打补丁、生成 llama-swap.yaml 和 src\tabbyAPI\config.yml
.\setup.ps1

# 2. Python 环境
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu130
.\.venv\Scripts\python -m pip install triton-windows
.\.venv\Scripts\python -m pip install -r src\exllamav3\requirements.txt

# 3. 安装打过补丁的 ExLlamaV3：从 Releases 下载最新版预编译包
.\.venv\Scripts\python -m pip install --no-deps --force-reinstall exllamav3-1.7.1+localllm033.cu130.torch2.11.0-cp312-cp312-win_amd64.whl

# 4. 安装 TabbyAPI
.\.venv\Scripts\python -m pip install -e src\tabbyAPI
```

- 预编译包在 [Releases](https://github.com/hamedorikun-1-0V0/LocalLLM/releases) 页面，适用于 Python 3.12 + torch 2.11.0 (cu130)，支持 RTX 30 / 40 / 50 系（`sm_86 / sm_89 / sm_120+PTX`）。**从 v0.3.0 / v0.3.2 升级到 v0.3.3 必须安装新 wheel**（本版在 `dflash2.cu`、`moe_handoff.cu` 与 `bindings.cpp` 中新增了单 Warp 最大耦合验证核、融合 MoE 换槽传输核、单 Warp 着陆核与零分配 C++ 换槽规划器）；全部 v0.3.3 提速优化均默认启用，已用 v0.3.2 的用户**无需修改 `llama-swap.yaml` 或重打 `tabbyAPI.patch`**（`patches\tabbyAPI.patch` 与 v0.3.0 / v0.3.2 一致，从 v0.3.0 跨版本升级请同步更新 `run_tabby_managed.py`、`llama-swap.yaml` 与 `src\tabbyAPI\config.yml`）。
- 第 4 步装 TabbyAPI 时**不要**带 `[cu13]` 之类的 extra，否则会装上官方的 ExLlamaV3，覆盖掉补丁版本。

### 自己编译（可选）

环境不同、或者想改代码时，可以不用预编译包，自己编译。需要额外安装 CUDA Toolkit 13.0、Visual Studio 2022（C++ 桌面开发）、LLVM（`scoop install llvm`，提供 clang-cl），然后把第 3 步换成：

```powershell
# 默认只编 RTX 40 系；其他显卡先设置，例如 $env:TORCH_CUDA_ARCH_LIST="8.6"
.\build_exllamav3.ps1
```

本目录要放在短路径下（比如 `D:\LocalLLM`）。链接时要把 200 多个目标文件的完整路径写进一条命令，路径太长会超过 Windows 命令行的长度上限，报 `link.exe failed: None`。

## 模型

配置模板默认使用公开可下载的模型：

- 主模型：`Qwen4-35B-N20B-A3B-Uncensored-EXL3-SC-4.22bpw-H8-V8-NG8`（需自行下载，不在本仓库）
- 草稿模型：`Qwen4-35B-A3B-Dflash2-CN-V2-EXL3-5.0bpw`，在 [Releases v0.1.0](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.1.0) 下载。它是 [RadixArk/Qwen4-35B-A3B-Dflash2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2) 用中文数据继续蒸馏后量化的版本（Apache-2.0），压缩包内含改动说明
- 独立 65K 4-bit 草稿提案头 v2（推荐，可选无损加速）：`Qwen4-35B-A3B-ProposalHead-65K-4bpw.safetensors`（仅 `64.63 MiB`），在 [Releases v0.3.3](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.3)（或 v0.3.2，文件一致）下载 `Qwen4-35B-A3B-ProposalHead-65K-4bpw-v2.zip` 解压覆盖到 `models\` 目录。v2 在中英高频词表基础上强制补齐了 Qwen4 分词器全部 33 个特殊与控制符（`<tool_call>`、`</tool_call>`、`<tool_response>`、`</tool_response>`、`<|fim_*|>` 等），仅用于草稿候选生成，验证仍走原完整 248K `lm_head`，保持 100% 严格无损；若未放入该文件，引擎会自动平滑回退到原 `lm_head`

将模型目录与提案头文件放到 `models\` 下。若改用其他模型或自行二次压制的轻量化模型（见 `FEATURES.md` 中的保浅压深 `LOD-K3` 思路），修改 `llama-swap.yaml` 中的 `useModelName`、`--cpu-moe-split-experts` 与 `src\tabbyAPI\config.yml` 中的 `model_name` 即可。

## 使用

双击 `本地LLM开关.vbs`，右下角出现托盘图标。

- OpenAI 兼容接口：`http://127.0.0.1:5000/v1`，模型名填 `qwen4-dflash`、`qwen4-dflash-512k`、`qwen4-256k` 等（见 `llama-swap.yaml`）
- 第一次请求会自动加载模型（二三十秒），10 分钟没有请求自动卸载
- 右键菜单可以手动切换档位、卸载、暂停自动加载、打开当前 TabbyAPI 状态监控页、设置开机启动

**`llama-swap.yaml` 里的参数是按作者机器调的**（`--cpu-moe-split-experts`、`EXL3_MOE_PINNED_MAX_MIB`、QSA 页数等）。显存或内存不同的话，先从 `qwen4-eco` 或 `qwen4-mini` 档开始，再逐步放宽。专家热度档案会在使用过程中自动积累，首次启动未预热时速度略低于稳态。

## 致谢

补丁里除了作者自己的改动，还合入或借鉴了以下上游提交、社区 PR 与开源研究，感谢原作者：

- **ExLlamaV3 社区 PR 与上游提交**：`#641`（Jean-David Rioux）、`#660 / #661 / #672 / #674 / #684`（Komeiji-Shiki）、`#690`（Heitor Felipe Soares Silva），`#490 / #551 / #589 / #622 / #623 / #667 / #712 / #732`，`#748 / #749 / #750`（及运行期 LoRA 融合 GEMM 与 `model_init` 后续提交），`#761 / #764 / #767 / #776 / #777 / #778 / #780`，以及上游 `f5dd6322`（Tensor Core 2D Hadamard）、`77fd6526`（MoE 空行竞态修复）、`5487ef0e`（C++ 4-way TinyLFU `NgramRowCache`）、`d02a8bfe`（`fewq_grid_y` 固定图网格封顶）、`2d476039`
- **TabbyAPI 社区 PR 与上游更新**：`#520`、`#526`（ExLlamaV3 运行期 LoRA 端点）、`#537`（Komeiji-Shiki）、`#538`、`#540`、`#541`、`#543`、`#544`、`#545`
- **跨项目启发**：[Creeper-of-Fire/llama-moe-tiering](https://github.com/Creeper-of-Fire/llama-moe-tiering)（Win32 `FILE_FLAG_NO_BUFFERING` 无缓冲直读与会话局部热专家）、`KurrynDev13/Basalt-Ada`（WDDM 显存后备系统 Commit 释放与休眠恢复思路）、`Wallawalla47/Infernix`（Windows 电源节流豁免与 DXGI/NVML 显存有界超预算）、`Dankpaws/DankAttn`（爆发式投机编辑）、`SpecForge#1377`（草稿头控制符补齐）、`sglang#55370`（GDN 验证高并行 `V_SPLIT`）、`seppia#290`（可变激活清除 `__ldg`）与 `Xolotl#164`（Intel `WAITPKG` 线程池轻睡眠）

## 许可证

- 脚本、文档、`patches/exllamav3.patch` 和预编译包：MIT（ExLlamaV3 本身为 MIT）
- `patches/tabbyAPI.patch`：AGPL-3.0（与 TabbyAPI 相同）
- Releases 里的草稿模型与 65K 提案头：Apache-2.0（与原模型相同）

详见 [LICENSE](LICENSE)。
