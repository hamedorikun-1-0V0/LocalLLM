# LocalLLM

在 12GB 显卡 + 32GB 内存的 Windows 电脑上本地运行 Qwen4-35B-A3B（MoE）的一套改造：

- 给 [ExLlamaV3](https://github.com/turboderp-org/exllamav3) 和 [TabbyAPI](https://github.com/theroyallab/tabbyAPI) 打的补丁，覆盖 CPU/GPU 混合 MoE（含 AVX-VNNI 单遍 8 行零溢出核、Intel 异构 P/E 双门铃与加权调度、单核融合 `topk+issue` 与 GPU `wait+collect`、1-Barrier 全 warp 并行预填路由核、Ada `bsz=2` MMA 与空行掩码快退、18 核 `dp4a` 栈溢出清零、整数平面 `1..8 bpw` 反洗牌、MoE FP16 归约寄存器 FP32 防溢出及零重捕长寿 MoE Decode Graph 底层原语）、**`M <= 16` 模板化确定性 Split-K EXL3 GEMM + `sm_89 EXL3_GEMM_H_ACC=1` + `CoopKernelAutotuner v12` 干净 L2 自动调优**、投机解码与独立 65K 4-bit 无损草稿提案头（v2 补齐全部 33 控制符 + 1024 行动态上下文 OOV 环与尾部 2048 近因优先）、严格无损 `BurstEdit` 代码爆发状态机与 **4 态 `ParametricSAM` 规范滚动哈希**（含局部编辑 4-tok 快速重同步）、`DSpark` 三档上下文成本调度（`Short <8K` / `MidLong 8K..24K` / `UltraLong >=24K`）、双缓冲异步前瞻起草（`EXL3_DRAFT_AHEAD`）、零磁盘弹性解码增益热槽（`EXL3_MOE_DECODE_BOOST_SLOTS`，含未锁页专家跳过防护）、FP64 无偏最大耦合验证核与图安全静态缓冲（`EXL3_MC_FAST`）、避让 CPU 窗 Warp-per-Tile 合并批换槽全栈（`EXL3_MOE_PROMO_BATCH` / `EXL3_MOE_PROMO_FAST` / PCIe 4.0 `EXL3_MOE_PROMOTE_MAX_BUDGET=16`）、64 MiB 默认流式词表 RAM 缓存（`EXL3_EMBED_CACHE_MB`）与跨块前瞻 PLE 异步预取、自适应单 Warp `GDN V_SPLIT=8/16` 核、运行期 LoRA（含 CUDA Graph 热插拔、Win10 防 TDR 拆弹、TabbyAPI 原子热替换与 `/lora-adapters` WebUI 面板）、256K～512K 长上下文矢量化 QSA（含 `NS-04` 跨验证行打包打分核 `EXL3_QSA_PACKED_FEWQ`、Triton 宽行 `paged decode` + `FAST_PREFIX`、超过 `EXL3_QSA_STATIC_SCORE_MB` 动态 QSA score 缓冲与 CUDA Graph 热补丁、稠密预填/`kv_only` 跳过冗余索引 Q 投影、量化 KV scale 有限夹断与非有限读端清零）、层优先多块溢出 MoE 预填调度（`EXL3_PREFILL_LAYER_MAJOR=1`，带层内 4K sub-chunk 与 L0 锁页预取）、`4K/16K` 混合 GDN 检查点阶梯 + 活跃锚点钉扎 + **`R5` 末条消息边界 GDN 检查点**、C++ `BC_LoopDetector` 与 `R6` 可配 DevCtx/GEMV 工作区缩池、并发混合批墙钟赤字公平调度（`EXL3_MIXED_FAIR_SCHED=1`）与闲时热槽预整理、非严格前缀缓存拼接（RelayCaching）配合 TabbyAPI `F3` 256-tok 系统提示词页边界对齐与跨修改隐藏 `<think>` 精确回放、Windows WDDM 混合异步预填与取消穿透/清理卸载（`EXL3_ASYNC_THREAD=1`）、32GB 物理内存统一守门护栏（`HostRamGuard` / `EXL3_RAM_HEADROOM_MIB`）、Qwen-VL 极端长宽比双端夹断与多图批量懒装卸、弹性借显存 16K 巨块预填与缓冲归还、Win32 无缓冲模型加载、自适应动态换槽，以及 Windows WDDM 显存后备 Commit 释放（省约 `10 GiB` 系统提交，带大预填前零窗口主动护盘、裸 DXGI 留白分块护栏、`pinned_host_alloc_guard` 零误报与 100ms 物理显存+D3DKMT 驱逐双保险看门狗）、三源真值驻留预订与 `SpillGuard` 安全扩容
- 一个托盘程序和 [llama-swap](https://github.com/mostlygeek/llama-swap) 配置：平时不占显存，收到请求自动加载，闲置自动卸载

> Unofficial patches for ExLlamaV3 and TabbyAPI, tuned for running large MoE models on a single 12 GB GPU under Windows. Not affiliated with the upstream projects — please do not report issues from this patch set upstream.

改了什么、每个开关的作用、实测数字以及尝试过但未采用的避坑清单，见 **[FEATURES.md](FEATURES.md)**。

作者机器上的参考速度（RTX 4070 Ti 12GB、i5-14600KF、32GB DDR4，PCIe 4.0 x16；主力档为正常 `T=1.0, top_p=0.95, top_k=20`、完整自然思考、100% 严格无损实测）：

| 档位 | 上下文与显存 / 内存 | 实测表现 |
| --- | --- | --- |
| 旗舰原精（`qwen4-dflash`） | 256K，`8,6` KV，91 席基座 + `BOOST-03` 自动弹性 `+14～16` 席热槽（`split=165`，总计 `105～107` 席，开机多留 ~600M 安全垫），S2 后进程 `PrivateCommit` 仅约 `5.5～7.2G` | 正常 `T=1.0` 完整自然思考严格无损实测（现已切换至 `Unbound v1.4 4.22bpw`）：**v0.3.7（Wave-9 + Wave-10）合入 `M<=16` 确定性 Split-K EXL3 GEMM + 干净 L2 自动调优 + `sm_89 H_ACC` + Triton 宽行 QSA + `#852` 动态 QSA 缓冲 + `ParametricSAM` + `R5` 末条消息 GDN 检查点 + `R6` 缩池省 `36.25 MiB` + PCIe 4.0 换槽预算 `16`**：冷 L2 稠密层微基准 `M=4/8` 提速 `1.02×～1.20×`、`M=128` 预填提速 `1.075×～1.314×`（`lm_head` `1.314×`）；91 席基座（未叠加 BOOST-03）端到端对称 ABBA 实测无草稿纯 `M=1` **`74.50 → 76.43 T/s (+2.58%)`**、代码生成 **`140.48～144.25 T/s`**、中文详析 **`99.29～107.76 T/s`**（同迭代数步长快 `6.8%`）、16K 源码冷预填 **`~3,231 tok/s`**（5.0s 首字）；`ParametricSAM` 跨标识符代码重构 `+7.50%`（`164.66 → 177.01 T/s`）、`R5` 20K 改写末条消息 TTFT **`-35.3%`**、`EXL3_MOE_PROMOTE_MAX_BUDGET=16` 四题材急切切换降单步耗时 `4.0%～6.7%`；继承 `v0.3.6` 的 `BurstEdit H=15` **`230.15 T/s`**、64K Elastic Jumbo 预填 `3,410.9 T/s`、并发混合批 ITL `max -97.74%` 与 13 项烤机 `0` TDR |
| 512K 超长文档（`qwen4-dflash-512k`） | 512K，`4,4` KV（满窗 2.81G 锁页） | >=48K 自动借显存走 16K 巨块预填（约 3,100～3,400 T/s，缓冲归还提速 7.57×），修改 System Prompt 走 RelayCaching 提速 18× |
| 游戏共存（`qwen4-eco`） | 128K，约 6.5G 显存 / 7.8G 内存 | 约 33～40 T/s |
| 极限双省（`qwen4-mini`） | 128K，约 5.6G 显存 / 5.5G 内存 | `v0.3.7` 对称 ABBA 实测无草稿 `M=1` **`21.04 → 23.07 T/s (+9.65%)`**、4K QSA 稀疏 + DFlash2 **`23.80 → 26.55 T/s (+11.56%)`** |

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
| ExLlamaV3 | [`e900f844`](https://github.com/turboderp-org/exllamav3/commit/e900f844f13616e818d686e6703232f64e9fdde9)（dev 分支，v1.7.1 之后；已挑选合入至上游 `v1.7.6+dev` 截至 2026-12-29 的多项无损核心核、CUDA Graph 运行期 LoRA 与优化） |
| TabbyAPI | [`9c601088`](https://github.com/theroyallab/tabbyAPI/commit/9c601088440e225979cc217473a767878beb024b)（main 分支，并挑选合入截至 2026-12-29 的运行期 LoRA 热替换、思考块 WebUI 与工具流修复） |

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
.\.venv\Scripts\python -m pip install --no-deps --force-reinstall exllamav3-1.7.1+localllm037.cu130.torch2.11.0-cp312-cp312-win_amd64.whl

# 4. 安装 TabbyAPI
.\.venv\Scripts\python -m pip install -e src\tabbyAPI
```

- 预编译包在 [Releases](https://github.com/hamedorikun-1-0V0/LocalLLM/releases) 页面，适用于 Python 3.12 + torch 2.11.0 (cu130)，支持 RTX 30 / 40 / 50 系（`sm_86 / sm_89 / sm_120+PTX`）。**v0.3.7（Wave-9 + Wave-10）包含新的 C++/CUDA 内核改动与 TabbyAPI 同步**：`M <= 16` 模板化确定性 Split-K EXL3 GEMM + `sm_89 EXL3_GEMM_H_ACC=1` + `CoopKernelAutotuner v12` 干净 L2 自动调优、`#837` MoE FP16 归约防溢出、`#852` 动态 QSA score 缓冲与 `g_tensor_cache` 清理、`#800` 整数平面反洗牌、`28e94fb8` C++ `BC_LoopDetector`、`R6` 可配 DevCtx/GEMV 工作区缩池（永久省 `36.25 MiB`）、Triton 宽行 `paged decode`、`ParametricSAM`、`R5` 末条消息 GDN 检查点、`BOOST-03` 跳过未锁页冷专家修复，以及 TabbyAPI LoRA 原子热替换、`/lora-adapters`、WebUI 思考块折叠/计时器与工具解析修复。
  - **从 `v0.3.6` 升级**：覆盖安装 `v0.3.7` wheel，并在 `src\tabbyAPI` 还原至 `9c601088` 后重打新的 `patches\tabbyAPI.patch`（共 43 个改动文件）；草稿模型 `DFlash2-CN-V3-5.0bpw` 与提案头 v2 未变更，无需重复下载。PCIe 4.0 x16 主机建议在 `llama-swap.yaml` 的高速锁页档加入 `EXL3_MOE_PROMOTE_MAX_BUDGET=16`。
  - **从 `v0.3.5.1` 及更早版本升级**：除上述步骤外，将 `src\tabbyAPI\config.yml` 中的 `sysmem_recurrent_cache` 与 `sysmem_multimodal_cache` 扩至 `1024`（见 `tabby_config.example.yml`），并在 `llama-swap.yaml` 全档开启 `EXL3_ASYNC_THREAD=1`、旗舰档使用 `split=165 + EXL3_MOE_DECODE_BOOST_SLOTS=16`。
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

- 主模型：[`Qwen4-35B-N20B-A3B-Unbound-v1.4-EXL3-SC-4.22bpw-H8-V8-NG8`](https://huggingface.co/collections/komeijishiki/qwen4-35b-n20b-a3b-unbound-v14-exl3)（需自行下载，不在本仓库；仍完全兼容旧版 `Uncensored-EXL3-SC-4.22bpw-H8-V8-NG8`，按需改配置里的模型名即可）
- 草稿模型：`Qwen4-35B-A3B-Dflash2-CN-V3-EXL3-5.0bpw`（推荐），在 [Releases v0.3.7](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.7)（与 v0.3.4～v0.3.6 文件一致）下载。它在 [RadixArk/Qwen4-35B-A3B-Dflash2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2) 中文蒸馏版（V2）的基础上，进一步使用精确 $-\nabla E[L]$ 损失（`e2e_tv`）端到端精炼并量化为 EXL3 5.0bpw（Apache-2.0，压缩包内含详细改动说明），14 题未见 OOD 对称 ABBA 4/4 全胜 V2，中文接受长度再涨 `+5.18%`；如需沿用旧版 `V2` 仍可从 [Releases v0.1.0](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.1.0) 获取
- 独立 65K 4-bit 草稿提案头 v2（推荐，可选无损加速）：`Qwen4-35B-A3B-ProposalHead-65K-4bpw.safetensors`（仅 `64.63 MiB`），在 [Releases v0.3.7](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.7)（与 v0.3.2～v0.3.6 文件一致）下载 `Qwen4-35B-A3B-ProposalHead-65K-4bpw-v2.zip` 解压覆盖到 `models\` 目录。v2 在中英高频词表基础上强制补齐了 Qwen4 分词器全部 33 个特殊与控制符（`<tool_call>`、`</tool_call>`、`<tool_response>`、`</tool_response>`、`<|fim_*|>` 等），仅用于草稿候选生成，验证仍走原完整 248K `lm_head`，保持 100% 严格无损；若未放入该文件，引擎会自动平滑回退到原 `lm_head`

将模型目录与提案头文件放到 `models\` 下。若改用其他模型或自行二次压制的轻量化模型（见 `FEATURES.md` 中的保浅压深 `LOD-K3` 思路），修改 `llama-swap.yaml` 中的 `useModelName`、`--cpu-moe-split-experts` 与 `src\tabbyAPI\config.yml` 中的 `model_name` 即可。

## 使用

双击 `本地LLM开关.vbs`，右下角出现托盘图标。

- OpenAI 兼容接口：`http://127.0.0.1:5000/v1`，模型名填 `qwen4-dflash`、`qwen4-dflash-512k`、`qwen4-256k` 等（见 `llama-swap.yaml`）
- 第一次请求会自动加载模型（二三十秒），10 分钟没有请求自动卸载
- 右键菜单可以手动切换档位、卸载、暂停自动加载、打开当前 TabbyAPI 状态监控页、设置开机启动

**`llama-swap.yaml` 里的参数是按作者机器调的**（`--cpu-moe-split-experts`、`EXL3_MOE_PINNED_MAX_MIB`、QSA 页数等）。显存或内存不同的话，先从 `qwen4-eco` 或 `qwen4-mini` 档开始，再逐步放宽。专家热度档案会在使用过程中自动积累，首次启动未预热时速度略低于稳态。

## 致谢

补丁里除了作者自己的改动，还合入或借鉴了以下上游提交、社区 PR 与开源研究，感谢原作者：

- **ExLlamaV3 社区 PR 与上游提交**：`#641`（Jean-David Rioux）、`#660 / #661 / #672 / #674 / #684`（Komeiji-Shiki）、`#690`（Heitor Felipe Soares Silva），`#490 / #551 / #588 / #589 / #622 / #623 / #667 / #712 / #732 / #735`，`#748 / #749 / #750`（及运行期 LoRA 融合 GEMM 与 `model_init` 后续提交），`#761 / #764 / #767 / #776 / #777 / #778 / #780`，`#792 / #796 / #800 / #820 / #829 / #830 / #831 / #837 / #841 / #842 / #847 / #850 / #851 / #852 / #856 / #865 / #866`，以及上游 `f5dd6322`（Tensor Core 2D Hadamard）、`77fd6526`（MoE 空行竞态修复）、`5487ef0e`（C++ 4-way TinyLFU `NgramRowCache`）、`d02a8bfe`（`fewq_grid_y` 固定图网格封顶）、`2d476039`、`c847c4e4`、`31a60be9`、`28e94fb8`（C++ `BC_LoopDetector`）、`388f43a3`、`a26ac285`、`7b7998f0`（Triton 宽行 `paged decode`）、`645c831e` + `c33e6dcb`（`M <= 16` 模板化 Split-K EXL3 GEMM 与干净 L2 自动调优）
- **TabbyAPI 社区 PR 与上游更新**：`#520`、`#526`（含后续 `2fc99d54` 运行期 LoRA 原子热替换与 `/lora-adapters`）、`#537`（Komeiji-Shiki）、`#538`、`#540`、`#541`、`#543`、`#544`、`#545`、`#552`、`#553`、`#554`、`#558`、`#559`、`#560` 及 `9ff9b928`、`8ba5d6dc`、`058bdf0d`、`2497e2ff`、`3c7c985a`
- **跨项目启发**：[Creeper-of-Fire/llama-moe-tiering](https://github.com/Creeper-of-Fire/llama-moe-tiering)（Win32 `FILE_FLAG_NO_BUFFERING` 无缓冲直读与会话局部热专家）、`KurrynDev13/Basalt-Ada`（WDDM 显存后备系统 Commit 释放与休眠恢复思路）、`Wallawalla47/Infernix`（Windows 电源节流豁免与 DXGI/NVML 显存有界超预算）、`Dankpaws/DankAttn`（爆发式投机编辑）、`SpecForge#1351 / #1377`（精确期望接受长度 `e2e_tv` 蒸馏损失与草稿头控制符补齐）、`sglang#55370`（GDN 验证高并行 `V_SPLIT`）、`seppia`（`#290` 可变激活清除 `__ldg`、`#451/#437` 混合批赤字公平调度、`Wave B` `4K/16K` 混合检查点与层优先多块预填思路）、`halocline`（`#148/#221` 量化 KV scale 有限夹断、`#161` Qwen-VL 极端长宽比双端夹断、`#193` QSA 跳过无用索引器 Q 投影）、`NInfer`（`37a539ac` 跨块前瞻 PLE 预取）与 `Xolotl#164`（Intel `WAITPKG` 线程池轻睡眠）

## 许可证

- 脚本、文档、`patches/exllamav3.patch` 和预编译包：MIT（ExLlamaV3 本身为 MIT）
- `patches/tabbyAPI.patch`：AGPL-3.0（与 TabbyAPI 相同）
- Releases 里的草稿模型与 65K 提案头：Apache-2.0（与原模型相同）

详见 [LICENSE](LICENSE)。
