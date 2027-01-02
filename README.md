# LocalLLM

> **[LocalLLM v0.3.9.1](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.9.1)** 修复了并发分词时特殊标记可能被当成普通文本的问题。已安装 v0.3.9 预编译包的用户只需更新引擎 Wheel 并重启后端。TabbyAPI、CUDA 扩展、模型和 12 个档位的运行参数保持不变。详见[升级与档位指南](docs/rc-0.3.9.md)、[特性说明](FEATURES.md)、[版本清单](versions.json)、[历史版本](docs/source-history.json)和[维护手册](docs/maintenance.md)。

在 12GB 显卡 + 32GB 内存的 Windows 电脑上本地运行 Qwen4-35B-A3B（MoE）的一套改造：

- 给 [ExLlamaV3](https://github.com/turboderp-org/exllamav3) 和 [TabbyAPI](https://github.com/theroyallab/tabbyAPI) 打的补丁，覆盖 CPU/GPU 混合 MoE（含 AVX-VNNI 单遍 8 行零溢出核与 **Wave-11 半比特 `1.5/2.5/3.5 bpw` AVX-VNNI + Split-K + 8-row pair**、**逐专家混 K [`EXL3-KFC`] 全速引擎**：单核 7 档合一 `dp4a_mixed`、多流并发 CUDA Graph DAG、Shadow 零 D2H 影子动态换槽与 `EXL3_MOE_MIXED_DYN_MAX_K=auto` 按层自适应 4/5 位上限、**双区选择性 MoE 锁页与精确下游规划器**、**Shadow 动态槽零磁盘弹性借还与 16K 弹性大预填（含容量门禁）**、零重录 `BOOST-03` 弹性热槽、变长批量反重排核 `moe_unswizzle_trellis_var` 与预填去碎片、Intel 异构 P/E 双门铃与加权调度、单核融合 `topk+issue` 与 GPU `wait+collect`、1-Barrier 全 warp 并行预填路由核、Ada `bsz=2` MMA 与空行掩码快退、18 核 `dp4a` 栈溢出清零、整数平面 `1..8 bpw` 反洗牌、MoE FP16 归约寄存器 FP32 防溢出及零重捕长寿 MoE Decode Graph 底层原语）、`M <= 16` 模板化确定性 Split-K EXL3 GEMM + `sm_89 EXL3_GEMM_H_ACC=1` + `CoopKernelAutotuner v12` 干净 L2 自动调优、投机解码与独立 65K 4-bit 无损草稿提案头（v2 补齐全部 33 控制符 + 1024 行动态上下文 OOV 环与尾部 2048 近因优先）、严格无损 `BurstEdit` 代码爆发状态机与 4 态 `ParametricSAM` 规范滚动哈希（含局部编辑 4-tok 快速重同步）、`DSpark` 三档上下文成本调度（`Short <8K` / `MidLong 8K..24K` / `UltraLong >=24K`）、双缓冲异步前瞻起草（`EXL3_DRAFT_AHEAD`）、零磁盘弹性解码增益热槽（`EXL3_MOE_DECODE_BOOST_SLOTS`，含未锁页专家跳过防护与双向状态同步）、FP64 无偏最大耦合验证核与图安全静态缓冲（`EXL3_MC_FAST`）、避让 CPU 窗 Warp-per-Tile 合并批换槽全栈（`EXL3_MOE_PROMO_BATCH` / `EXL3_MOE_PROMO_FAST` / PCIe 4.0 `EXL3_MOE_PROMOTE_MAX_BUDGET=16`）、64 MiB 默认流式词表 RAM 缓存（`EXL3_EMBED_CACHE_MB` + Windows 流式 `Embedding.prefetch_tokens`）与跨块前瞻 PLE 异步预取、自适应单 Warp `GDN V_SPLIT=8/16` 核、运行期 LoRA（含 CUDA Graph 热插拔、Win10 防 TDR 拆弹、**全 256 专家严验的 PEFT 3D `mlp.experts` 输出空间低秩投影折叠**、TabbyAPI 原子热替换与 `/lora-adapters` WebUI 面板）、256K～512K 长上下文矢量化 QSA（含 `NS-04` 跨验证行打包打分核 `EXL3_QSA_PACKED_FEWQ`、Triton 宽行 `paged decode` + `FAST_PREFIX`、超过 `EXL3_QSA_STATIC_SCORE_MB` 动态 QSA score 缓冲与 CUDA Graph 热补丁、500K QSA/MoE 锁页协同上限与 2 的幂页桶扩容去重、稠密预填/`kv_only` 跳过冗余索引 Q 投影、量化 KV scale 有限夹断与非有限读端清零）、层优先多块溢出 MoE 预填调度（`EXL3_PREFILL_LAYER_MAJOR=1`，带层内 4K sub-chunk 与 L0 锁页预取）、`4K/16K` 混合 GDN 检查点阶梯 + 活跃锚点钉扎 + `R5` 末条消息边界 GDN 检查点 + 低内存检查点保底淘汰修复、C++ `BC_LoopDetector` 与 `R6` 可配 DevCtx/GEMV 工作区缩池、并发混合批墙钟赤字公平调度（`EXL3_MIXED_FAIR_SCHED=1`）与闲时热槽预整理、非严格前缀缓存拼接（RelayCaching）配合 TabbyAPI `F3` 256-tok 系统提示词页边界对齐与跨修改隐藏 `<think>` 精确回放、Windows WDDM 混合异步预填与取消穿透/异常锁存/断连安全锁屏障（`EXL3_ASYNC_THREAD=1`）、32GB 物理内存统一守门护栏（`HostRamGuard` / `EXL3_RAM_HEADROOM_MIB`）、Qwen-VL 极端长宽比双端夹断与多图批量懒装卸（含部分加载 OOM 回滚重试、`sha256` 指纹缓存与坏图 HTTP 400）、弹性借显存 16K 巨块预填与缓冲归还、Win32 无缓冲模型加载、自适应动态换槽（含可选 `EXL3_MOE_PROMOTE_ADAPTIVE=2` 低换槽模式与零漏计遥测），以及 Windows WDDM 显存后备 Commit 释放（省约 `10 GiB` 系统提交，带分段所有权核验恢复、向量化扫页、空闲延迟重释、大预填前零窗口主动护盘、裸 DXGI 留白分块护栏、`pinned_host_alloc_guard` 零误报与 100ms 物理显存+D3DKMT 驱逐双保险看门狗）、三源真值驻留预订与 `SpillGuard` 安全扩容
- 一个托盘程序和 [llama-swap](https://github.com/mostlygeek/llama-swap) 配置：平时不占显存，收到请求自动加载，闲置自动卸载

> Unofficial patches for ExLlamaV3 and TabbyAPI, tuned for running large MoE models on a single 12 GB GPU under Windows. Not affiliated with the upstream projects — please do not report issues from this patch set upstream.

改了什么、每个开关的作用、实测数字以及尝试过但未采用的避坑清单，见 **[FEATURES.md](FEATURES.md)**。

作者机器上的参考速度（RTX 4070 Ti 12GB、i5-14600KF、32GB DDR4，PCIe 4.0 x16；主力档为正常 `T=1.0, top_p=0.95, top_k=20`、完整自然思考、100% 严格无损实测）：

| 档位 | 上下文与显存 / 内存 | 实测表现 |
| --- | --- | --- |
| 旗舰原精（`qwen4-dflash`） | 256K，`8,6` KV，91 席基座 + `BOOST-03` 自动弹性 `+14～16` 席热槽（`split=165`，总计 `105～107` 席，开机多留 ~600M 安全垫），S2 后进程 `PrivateCommit` 仅约 `5.5～7.2G` | 正常 `T=1.0` 完整自然思考严格无损实测（默认 `Unbound v1.4 4.22bpw`）：`v0.3.7` 合入 `M<=16` Split-K EXL3 GEMM + 干净 L2 调优 + `sm_89 H_ACC` + Triton 宽行 QSA + `#852` 动态 QSA 缓冲 + `ParametricSAM` + `R5`/`R6` + PCIe 4.0 换槽预算 `16`，91 席基座端到端对称 ABBA 无草稿 `M=1` **`76.43 T/s`**、代码生成 **`140.48～144.25 T/s`**、中文详析 **`99.29～107.76 T/s`**、16K 源码冷预填 **`~3,231 tok/s`**、`BurstEdit H=15` **`230.15 T/s`** |
| **混 K 满血主力（`qwen4-dflash-kfc` / `qwen4-dflash-kfc-lora`）** | 256K，`8,6` KV，默认 `EXL3-KFC-v2-3.50bpw`（`split=156`，100 席基座 [52 钉死 + 48 动态槽] + `BOOST-03` 弹性最多 `+12` 席至 `112` 席，`LOCAL_FLOOR_MB=512`，`EXL3_PREFILL_ELASTIC_JUMBO=1`，同样兼容 `KFC-v1`） | **v0.3.8～v0.3.8.4 逐专家混 K 全速引擎**：`KFC-v2-3.50bpw` 同口径实测无草稿 `M=1` **`87.44～87.89 T/s`**、代码生成 **`177.26～183.15 T/s`**、中文详析 **`129.08～135.10 T/s`**、16K INT8 去碎片预填 **`3,607～3,625 tok/s`**、16K 后解码 **`94.21～94.69 T/s`**；**v0.3.8.4 新增混 K 动态槽零磁盘借还与 16K 弹性大预填**：`>=48K` 自动 `0.27s` 零磁盘借 `2,592 MiB` / `0.62～0.63s` 批量 DMA 收回（0 Graph 重录），**52K 冷预填 `4,064.1 tok/s`（预填后解码 `106.3 T/s`）、128K 冷预填 `4,252.4 tok/s`（预填后解码 `96.5 T/s`，全程保有 `4,170 MiB` NVML 余量）**；**极限压测全过**：临时扩窗 **500K 冷读（`174.27s`）+ 改尾复用 `493,568 tok`（`4.08s`）**、**253K 连续 62 轮真工具调用 `62/62` 全对**、**24 批 328 张不同图（532,566 视觉 token）零报错**；热挂 PEFT 3D 路由专家输出投影 LoRA 逐个核验全 256 专家（`0.79～0.94s`），推理仅 `+0.11～0.12 ms/tok`、`+1.0～1.2 MiB` 显存、`0` Graph 重录 |
| **混 K 高精度（`qwen4-dflash-kfc-450`，v0.3.8.3 新增、v0.3.8.4 补齐全层锁页）** | 256K，`8,6` KV，`EXL3-KFC-v2-4.50bpw`（`split=180`，**`EXL3_MOE_MIXED_DYN_SLOTS=8`** 较 32 槽省约 `1.5 GiB` 物理内存、`EXL3_MOE_MIXED_DYN_MAX_K=auto` 按层自选 4/5 位上限、11 GiB 双区选择性锁页、预填上限 `4096`） | **v0.3.8.4 双区选择性锁页**将 11 GiB 帽下可换入专家从 `5,693/6,307`（L37–L39 3 层盲区）提升至 **`6,307/6,307`（100% 全覆盖、40/40 全层 `BOOST-03`、锁页反降 `258 MiB` 至 `11,006 MiB`）**，512K 8 GiB 帽下盲区层由 `12 → 0`；常规 `DFlash2` 解码再涨 **`+4.34%`**（`85.34 → 89.04 T/s`，16K 冷预填客观代价 `+2.90%`），并支持 Vision 读图零磁盘微借 `967.5 MiB`（`0.24s` 借出 / `0.39s` 收回）；内存充裕宿主机改设 32 槽 + `JUMBO=1` 可解锁 16K 弹性大预填（52K **`3,298.2 → 3,663.3 tok/s [+11.1%]`**）；同口径无草稿 `M=1` **`75.41～76.58 T/s`**、代码 **`144.78～152.29 T/s`**、中文 **`109.68～117.61 T/s`**、16K 预填 **`3,036～3,191 tok/s`**；8 槽方案通过 **500K 冷读（`212.78s`）+ 改尾复用 `499,712 tok`（`1.00s`）**、**253K 62 轮真工具调用 `62/62` 全对**（最低可用内存 `894 → 2,885 MiB`）、**328 图 + 单批 128 图与 4K 读图**全过 |
| 512K 超长文档（`qwen4-dflash-512k`） | 512K，`4,4` KV（满窗 2.81G 锁页） | >=48K 自动借显存走 16K 巨块预填（约 3,100～3,400 T/s，缓冲归还提速 7.57×），修改 System Prompt 走 RelayCaching 提速 18× |
| 游戏共存（`qwen4-eco`） | 128K，约 6.5G 显存 / 7.8G 内存 | 约 33～40 T/s |
| 极限双省（`qwen4-mini`） | 128K，约 5.6G 显存 / 5.5G 内存 | `v0.3.7` 对称 ABBA 实测无草稿 `M=1` **`21.04 → 23.07 T/s (+9.65%)`**、4K QSA 稀疏 + DFlash2 **`23.80 → 26.55 T/s (+11.56%)`** |

---

## 目录

```
patches/exllamav3.patch     ExLlamaV3 补丁
patches/tabbyAPI.patch      TabbyAPI 补丁
versions.json               锁定上游基底、两个 Fork 的提交和文件树、补丁及发布文件摘要
setup.ps1                   按清单安装并生成配置，可选上游加补丁路径
tools/release.py            校验版本、生成差异和验收候选版
tools/upstream.py           按需检查上游更新与冲突
build_exllamav3.ps1         编译 ExLlamaV3
llama-swap.example.yaml     12 个档位，含 3 个原有 KFC 档和 2 个可选代码档
tools/smoke_profile.py      使用锁定的 Wheel 在独立进程内验证指定档位
tabby_config.example.yml    TabbyAPI 配置模板
tools/check_tokenizer_concurrency.py  在 CPU 上交错验证长短请求和缓存命中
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

上表是补丁基底。本版对应公开源码分支 [ExLlamaV3 `localllm`](https://github.com/hamedorikun-1-0V0/exllamav3/tree/localllm)（标签 `localllm-v0.3.9.1`）与 [TabbyAPI `localllm`](https://github.com/hamedorikun-1-0V0/tabbyAPI/tree/localllm)（标签 `localllm-v0.3.9.1`），完整提交号、Git 文件树与补丁 SHA-256 见 [versions.json](versions.json)。

## 安装

需要：Windows 10/11、NVIDIA 显卡（RTX 30 / 40 / 50 系，驱动支持 CUDA 13）、Python 3.12、Git、[llama-swap](https://github.com/mostlygeek/llama-swap)（`scoop install llama-swap`，或者把 `llama-swap.exe` 放到本目录）。

```powershell
# 1. 克隆本仓库到短路径（例如 D:\LocalLLM），按 versions.json 检出并核验源码
# 默认检出并核对两个 Fork 的 localllm-v0.3.9.1 标签。需要从上游基底重建时，在空目录使用 -Source Patch
# 若要复用已有的模型目录，可改为 .\setup.ps1 -ModelsPath D:\LocalLLM\models
git clone --branch v0.3.9.1 https://github.com/hamedorikun-1-0V0/LocalLLM.git D:\LocalLLM
cd D:\LocalLLM
.\setup.ps1
.\setup.ps1 -CheckOnly

# 2. Python 环境
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu130
.\.venv\Scripts\python -m pip install triton-windows
.\.venv\Scripts\python -m pip install -r src\exllamav3\requirements.txt

# 3. 从 Releases v0.3.9.1 下载并安装三架构预编译 Wheel（Unbound 与 KFC 全部档位共用）
.\.venv\Scripts\python -m pip install --no-deps .\exllamav3-1.7.1+localllm0391.cu130.torch2.11.0-cp312-cp312-win_amd64.whl

# 4. 安装 TabbyAPI
.\.venv\Scripts\python -m pip install -e src\tabbyAPI
```

第 4 步使用普通安装即可。`[cu13]` 等额外依赖可能覆盖本项目的引擎。预编译包在 [Releases v0.3.9.1](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.9.1)，面向 Windows x64、Python 3.12、PyTorch 2.11.0+cu130，包含 `sm_86`、`sm_89`、`sm_120` 与前向 PTX。新功能、代码档取舍与回退说明见 [v0.3.9.1 指南](docs/rc-0.3.9.md)。

### v0.3.9.1 并发分词修复

当一个长请求正在分块编码，另一个请求恰好改变 `encode_special_tokens` 时，旧版可能产生错误的 token 序列，并在重复请求中复用。现在同一分词器允许相同模式并行，切换模式会等待当前批次结束。直接调用 `num_tokens()` 时，计数也不再受前一次编码模式影响。

**从 v0.3.9 预编译版升级**，请先停止旧后端，将下载的 Wheel 放在项目根目录，运行以下命令，再启动后端。重启会清除进程内旧的分词结果。源码安装请检出引擎的 `localllm-v0.3.9.1` 标签。其他安装方式和回退步骤见[升级指南](docs/rc-0.3.9.md#安装升级和回退)。

```powershell
.\.venv\Scripts\python -m pip install --no-deps --force-reinstall .\exllamav3-1.7.1+localllm0391.cu130.torch2.11.0-cp312-cp312-win_amd64.whl
```

### v0.3.9 主要更新

- **公共稳定性与真实缺陷修复（全部档位生效）**：
  - **慢盘磁盘 KV 写回优化**：空闲写回受待写页上限约束，淘汰 CPU 页时改为只等待对应单页并优先置顶（不越过 `flush`/`stop` 与同名删除屏障，Windows 下等待期间自动临时恢复普通 I/O 优先级，写线程异常退出不再死等）；
  - **DFlash2 线程局部录图与重试**：改用线程局部 CUDA Graph 捕获，仅对可识别的捕获失效切新流重试，真实异常/OOM/粘性错误直接透传（可用 `EXL3_DFLASH2_CAPTURE_MODE=global` 回退）；
  - **5 项真实代码缺陷修复与静态门禁**：删除 `VariantSafetensorsCollection.commit_deferred_load()` 重复定义遮蔽、修复 Windows `_Win32SharedView` 不可字节写问题、修复 `bc_dsa.py` 变量先用后赋与 `vendor/fla/l2norm.py` 缺失类包装、修复 TabbyAPI `endpoints/server.py` 在 Python 3.10 下缺少 `BaseExceptionGroup`，并将 AST 重名扫描与 `ruff F821,F822` 写入发版校验工具；
  - **可观测性补齐**：ExLlamaV3 与 TabbyAPI `/v1/status`、`/metrics` 新增 9 项监控指标，覆盖磁盘页等待、小批量 n-gram 查表等待与固定专家对换耗时。
- **EXL3-KFC 混 K 进阶特性与 2 个可选代码档（默认关闭，日常 10 档零改动）**：
  - 新增 `mul1` 混 K 多行验证 CUDA 核（`EXL3_MOE_MIXED_GEMV_MIN_ROWS`，已消除 SM86/SM120 栈溢出）、短提示分组融合预填（`EXL3_MOE_MIXED_PREFILL_ROWS`）、等位宽固定 GPU 专家原地事务对换（`EXL3_MOE_FIXED_SWAP` + 原生 C++ `exl3_moe_fixed_exchange` 双缓冲可回滚事务）、每层 GPU 专家 MiB 预算（`EXL3_MOE_GPU_EXPERT_MIB`）、自动 BOOST 额外显存余量（`EXL3_MOE_DECODE_BOOST_EXTRA_MB`）以及可选整场会话热度统计（`EXL3_EXPERT_STATS_MODE=session`，默认保持 `ema`）；所有改变浮点舍入的实验开关仅在启用时进入磁盘缓存指纹，日常路径缓存格式不变；
  - 3.50 和 4.50 的两个代码档均默认每层最多 4 个 BOOST 槽。RTX 4070 Ti 12 GB 上的两轮固定回放中，相对各自日常档，3.50 代码档综合速度高 1.57%，4.50 代码档低约 2.1%，对应的段末最低 CUDA 空闲显存分别多约 250 和 496 MiB。
  - 4.50 代码档将 `EXL3_MOE_DECODE_BOOST_SLOTS` 调到 8 后，两轮固定回放为 104.18 tok/s，日常档为 102.54 tok/s（+1.60%）。另一次只跑 8 槽的 1 小时稳定性测试完成 1,400 个任务，整卡最低空闲显存为 255.5 MiB。长测没有其他档位作对照，无法由它计算提速幅度。
- **公开源码 Fork 与可复现发版工具链**：正式切换至 `hamedorikun-1-0V0/exllamav3` 与 `hamedorikun-1-0V0/tabbyAPI` 双源码 Fork（均保留完整官方 Git 历史与 17 个 `localllm-v*` 历史标签），配合 `versions.json`、`setup.ps1` 和 `tools/{release,upstream,build_wheel,test_wheel,smoke_profile}.py` 支持一键检出核验与补丁重放。
- **从 v0.3.8.4 升级**，建议保留旧目录，按上文在新的短路径完成安装，并用 `.\setup.ps1 -ModelsPath D:\LocalLLM\models` 复用已有模型、DFlash2 CN V3 和 65K 提案头 v2。完整补丁只适用于清单指定的上游基底，请勿叠加到已打补丁的旧源码上。

### 历史记录 · v0.3.8.4

以下内容保留 v0.3.8.4 当时的更新说明。安装当前正式版请使用上文的 `localllm0391` Wheel。

- 预编译包在 [Releases](https://github.com/hamedorikun-1-0V0/LocalLLM/releases) 页面，适用于 Python 3.12 + torch 2.11.0 (cu130)，支持 RTX 30 / 40 / 50 系（`sm_86 / sm_89 / sm_120+PTX`）。**v0.3.8.4 双区选择性 MoE 锁页、混 K 动态槽零磁盘借还与 16K 弹性大预填（纯 Python 更新，复用已验 `v0.3.8.1` 三架构 `.pyd`，`tabbyAPI` 无变动）**：
  - **双区选择性 MoE 锁页与精确下游规划器（消除 `4.50bpw` 尾部锁页盲区）**：`model.py` 在 header 预扫描阶段记录各层精确尺寸，`moe_cpu_host.py` 拆分热锁页区（`arena`）与冷分页区（`cold_arena`），优先锁页所有可换入动态专家，剩余预算再整层回填不可换入专家。`4.50bpw` 8 槽档在 256K（11 GiB 帽）下可换入专家从 `5,693/6,307`（L37–L39 3 层盲区）升至 **`6,307/6,307`（100% 覆盖、40/40 全层 `BOOST-03`、总锁页反降 `258 MiB` 至 `11,006 MiB`）**，512K（8 GiB 帽）盲区层从 `12 → 0`；常规 `DFlash2` 解码提速 **`+4.34%`**（`85.34 → 89.04 T/s`），4 对 8 进程严格逐字节等价核验 `816/816` 哈希全 `0.00000000`；
  - **混 K 动态槽零磁盘借还 + 16K 弹性大预填与容量门禁**：为 Shadow-Backed 混 K 层实现整块 `_mixed_dyn_slab` 零磁盘借出与两阶段批量 `PinnedArena` H2D DMA 收回（`0.24～0.31s` 借出 / `0.45～0.63s` 收回，较均匀 K 读盘快约 6 倍，**0 次 Split CUDA Graph 重录**，冻结放置全 40 层占用槽 SHA-256 与 `logits` 零误差）；新增 `Model.base_vram_loan_capacity_bytes()` 与 `Generator._elastic_jumbo_supported_by_model()` 容量门禁，自动放行 `3.50/48`（`2,880 MiB`，52K `4,064.1 tok/s` / 128K `4,252.4 tok/s`）与 `4.50/32`（`2,340 MiB`，52K `+11.1%` 至 `3,663.3 tok/s`）开启 16K 弹性大预填，自动拦截 `4.50/8`（仅 `585 MiB`）避免误触大预填同时保留 Vision `960+ MiB` 零磁盘读图微借；`llama-swap.example.yaml` 已在 `qwen4-dflash-kfc` 与 `qwen4-dflash-kfc-lora` 启用 `EXL3_PREFILL_ELASTIC_JUMBO=1`；
  - **Wave-1 无损微优化与 MoE 宿主并发生命周期深度加固**：补齐 Windows 磁盘流式 `Embedding.prefetch_tokens` 零内存预取；修复 `PLE` 解码快速缓存每步重建；新增可选低换槽模式 `EXL3_MOE_PROMOTE_ADAPTIVE=2`（换槽量降 ~59%，生产默认保持 `1`）与 `EXL3_MOE_PROMOTE_TELEMETRY=1` 精确守恒遥测（6/6 实跑超 3.4 万次换槽 `GAP == 0`）；封堵 `autosplit` 重试二次置换、超时 `shutdown` 句柄泄漏、纯内存换槽双向事务回滚、双 CUDA 流 `dev_count` 原子发布、4 条提交路径锁内 `_check_usable()` 复查、`_issue_compute` 异常顺序、128 事件池全局设备锁与 `python -O` 免疫显式校验等高并发/异常边界；
  - **从 `v0.3.8.3` 升级**：覆盖安装 `v0.3.8.4` wheel 即可（`patches\tabbyAPI.patch`、草稿模型 `DFlash2-CN-V3` 与 65K 提案头 v2 均无变动，无需重打补丁或重复下载）；使用 `qwen4-dflash-kfc` / `qwen4-dflash-kfc-lora` 的用户建议将 `llama-swap.yaml` 中的 `EXL3_PREFILL_ELASTIC_JUMBO` 改为 `1` 开启 48K+ 零磁盘弹性大预填；
  - **从 `v0.3.8.2` / `v0.3.8.1` / `v0.3.8` 升级**：覆盖安装 `v0.3.8.4` wheel，并在 `src\tabbyAPI` 还原至 `9c601088` 后**务必重打本版 `patches\tabbyAPI.patch`**（补齐 v0.3.8.3 的并发安全锁、断连线程屏障、视觉塔回滚与坏图 400 处理）；
  - **从 `v0.3.7` 及更早版本升级**：除上述步骤外，重打 `patches\tabbyAPI.patch` 一并修复 `v0.3.7` HTTP 500 故障；从 `v0.3.6` 及更早升级建议高速锁页档加 `EXL3_MOE_PROMOTE_MAX_BUDGET=16`，从 `v0.3.5.1` 及更早升级需将 `src\tabbyAPI\config.yml` 中 `sysmem_recurrent_cache` 与 `sysmem_multimodal_cache` 扩至 `1024`。
  - 此前 `v0.3.8.1`～`v0.3.8.3` 的全部修复与优化均完整包含在本版中。

### 自己编译（可选）

环境不同、或者想改代码时，可以不用预编译包，自己编译。需要额外安装 CUDA Toolkit 13.0、Visual Studio 2022（C++ 桌面开发）、LLVM（`scoop install llvm`，提供 clang-cl），然后把第 3 步换成：

```powershell
# 默认只编 RTX 40 系；其他显卡先设置，例如 $env:TORCH_CUDA_ARCH_LIST="8.6"
.\build_exllamav3.ps1
```

本目录要放在短路径下（比如 `D:\LocalLLM`）。链接时要把 200 多个目标文件的完整路径写进一条命令，路径太长会超过 Windows 命令行的长度上限，报 `link.exe failed: None`。

## 模型

配置模板默认使用公开可下载的模型：

- 主模型（二选一，均需自行下载，不在本仓库）：
  - 默认全精 4.22bpw：[`Qwen4-35B-N20B-A3B-Unbound-v1.4-EXL3-SC-4.22bpw-H8-V8-NG8`](https://huggingface.co/collections/komeijishiki/qwen4-35b-n20b-a3b-unbound-v14-exl3)（兼容旧版 `Uncensored-EXL3-SC-4.22bpw-H8-V8-NG8`）
  - 可选逐专家混 K 轻量高敏版（`qwen4-dflash-kfc` / `qwen4-dflash-kfc-lora` / `qwen4-dflash-kfc-450`）：
    - 日常主力推荐 [`spiritbuun/Qwen4-35B-A3B-EXL3-KFC-v2-3.50bpw`](https://huggingface.co/spiritbuun/Qwen4-35B-A3B-EXL3-KFC-v2-3.50bpw)（同样兼容原 [`v1-3.50bpw`](https://huggingface.co/spiritbuun/Qwen4-35B-A3B-EXL3-KFC-3.50bpw)；不含共享 `ngram_embedding.safetensors` 仅约 `17.10 GiB`，同盘可硬链接复用已有 `ngram_embedding.safetensors` 省 `19.37 GiB`；支持在 `qwen4-dflash-kfc-lora` 档毫秒级热插拔社区 PEFT 3D 路由专家投影 LoRA，如 `OpenUncensored/Qwen4-35B-A3B-Uncensored-LoRA`、`nchapman/Qwen4-35B-A3B-Heretic-LoRA`）
    - 高精度可选 [`spiritbuun/Qwen4-35B-A3B-EXL3-KFC-v2-4.50bpw`](https://huggingface.co/spiritbuun/Qwen4-35B-A3B-EXL3-KFC-v2-4.50bpw)（对应 `qwen4-dflash-kfc-450`，同盘硬链接复用 `ngram_embedding.safetensors` 仅约 `20.84 GiB`，`v0.3.8.3` 起自动启用 `EXL3_MOE_MIXED_DYN_MAX_K=auto` 与 8 槽省内存配置，`v0.3.8.4` 补齐全 40 层双区选择性锁页与 Vision 读图零磁盘微借）
- 草稿模型：`Qwen4-35B-A3B-Dflash2-CN-V3-EXL3-5.0bpw`（推荐），在 [Releases v0.3.9.1](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.9.1)（与 v0.3.4～v0.3.9 文件一致）下载。它在 [RadixArk/Qwen4-35B-A3B-Dflash2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2) 中文蒸馏版（V2）的基础上，进一步使用精确 $-\nabla E[L]$ 损失（`e2e_tv`）端到端精炼并量化为 EXL3 5.0bpw（Apache-2.0，压缩包内含详细改动说明），14 题未见 OOD 对称 ABBA 4/4 全胜 V2，中文接受长度再涨 `+5.18%`；如需沿用旧版 `V2` 仍可从 [Releases v0.1.0](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.1.0) 获取
- 独立 65K 4-bit 草稿提案头 v2（推荐，可选无损加速）：`Qwen4-35B-A3B-ProposalHead-65K-4bpw.safetensors`（仅 `64.63 MiB`），在 [Releases v0.3.9.1](https://github.com/hamedorikun-1-0V0/LocalLLM/releases/tag/v0.3.9.1)（与 v0.3.2～v0.3.9 文件一致）下载 `Qwen4-35B-A3B-ProposalHead-65K-4bpw-v2.zip` 解压覆盖到 `models\` 目录。v2 在中英高频词表基础上强制补齐了 Qwen4 分词器全部 33 个特殊与控制符（`<tool_call>`、`</tool_call>`、`<tool_response>`、`</tool_response>`、`<|fim_*|>` 等），仅用于草稿候选生成，验证仍走原完整 248K `lm_head`，保持 100% 严格无损；若未放入该文件，引擎会自动平滑回退到原 `lm_head`

将模型目录与提案头文件放到 `models\` 下。若改用其他模型或自行二次压制的轻量化模型（见 `FEATURES.md` 中的保浅压深 `LOD-K3` 思路），修改 `llama-swap.yaml` 中的 `useModelName`、`--cpu-moe-split-experts` 与 `src\tabbyAPI\config.yml` 中的 `model_name` 即可。

## 使用

双击 `本地LLM开关.vbs`，右下角出现托盘图标。

日常使用继续选原来的档位。处理长代码时，可以在托盘里选 **KFC v2 3.50 代码档** 或 **KFC v2 4.50 代码档**。客户端对应的模型 ID 为 `qwen4-dflash-kfc-code` 和 `qwen4-dflash-kfc-450-code`。

- OpenAI 兼容接口：`http://127.0.0.1:5000/v1`，模型名填 `qwen4-dflash`、`qwen4-dflash-512k`、`qwen4-256k` 等（见 `llama-swap.yaml`）
- 第一次请求会自动加载模型（二三十秒），10 分钟没有请求自动卸载
- 右键菜单可以手动切换档位、卸载、暂停自动加载、打开当前 TabbyAPI 状态监控页、设置开机启动

**`llama-swap.yaml` 里的参数是按作者机器调的**（`--cpu-moe-split-experts`、`EXL3_MOE_PINNED_MAX_MIB`、QSA 页数等）。显存或内存不同的话，先从 `qwen4-eco` 或 `qwen4-mini` 档开始，再逐步放宽。专家热度档案会在使用过程中自动积累，首次启动未预热时速度略低于稳态。

## 致谢

补丁里除了作者自己的改动，还合入或借鉴了以下上游提交、社区 PR 与开源研究，感谢原作者：

- **ExLlamaV3 社区 PR 与上游提交**：`#641`（Jean-David Rioux）、`#660 / #661 / #672 / #674 / #684`（Komeiji-Shiki）、`#690`（Heitor Felipe Soares Silva），`#490 / #551 / #588 / #589 / #622 / #623 / #667 / #712 / #732 / #735`，`#748 / #749 / #750`（及运行期 LoRA 融合 GEMM 与 `model_init` 后续提交），`#761 / #764 / #767 / #776 / #777 / #778 / #780`，`#792 / #796 / #800 / #820 / #829 / #830 / #831 / #837 / #841 / #842 / #847 / #850 / #851 / #852 / #856 / #865 / #866`，以及上游 `f5dd6322`（Tensor Core 2D Hadamard）、`77fd6526`（MoE 空行竞态修复）、`5487ef0e`（C++ 4-way TinyLFU `NgramRowCache`）、`d02a8bfe`（`fewq_grid_y` 固定图网格封顶）、`2d476039`、`c847c4e4`、`31a60be9`、`28e94fb8`（C++ `BC_LoopDetector`）、`388f43a3`、`a26ac285`、`7b7998f0`（Triton 宽行 `paged decode`）、`645c831e` + `c33e6dcb`（`M <= 16` 模板化 Split-K EXL3 GEMM 与干净 L2 自动调优）
- **TabbyAPI 社区 PR 与上游更新**：`#520`、`#526`（含后续 `2fc99d54` 运行期 LoRA 原子热替换与 `/lora-adapters`）、`#537`（Komeiji-Shiki）、`#538`、`#540`、`#541`、`#543`、`#544`、`#545`、`#552`、`#553`、`#554`、`#558`、`#559`、`#560` 及 `9ff9b928`、`8ba5d6dc`、`058bdf0d`、`2497e2ff`、`3c7c985a`
- **跨项目启发**：[Creeper-of-Fire/llama-moe-tiering](https://github.com/Creeper-of-Fire/llama-moe-tiering)（Win32 `FILE_FLAG_NO_BUFFERING` 无缓冲直读与会话局部热专家）、`KurrynDev13/Basalt-Ada`（WDDM 显存后备系统 Commit 释放与休眠恢复思路）、`Wallawalla47/Infernix`（Windows 电源节流豁免与 DXGI/NVML 显存有界超预算）、`Dankpaws/DankAttn`（爆发式投机编辑）、`SpecForge#1351 / #1377`（精确期望接受长度 `e2e_tv` 蒸馏损失与草稿头控制符补齐）、`sglang#55370`（GDN 验证高并行 `V_SPLIT`）、`seppia`（`#290` 可变激活清除 `__ldg`、`#451/#437` 混合批赤字公平调度、`Wave B` `4K/16K` 混合检查点与层优先多块预填思路）、`halocline`（`#148/#221` 量化 KV scale 有限夹断、`#161` Qwen-VL 极端长宽比双端夹断、`#193` QSA 跳过无用索引器 Q 投影）、`NInfer`（`37a539ac` 跨块前瞻 PLE 预取）、`Xolotl#164`（Intel `WAITPKG` 线程池轻睡眠）以及 `spiritbuun`（EXL3-KFC 逐专家混位宽量化权重生态）

## 许可证

- 脚本、文档、`patches/exllamav3.patch` 和预编译包：MIT（ExLlamaV3 本身为 MIT）
- `patches/tabbyAPI.patch`：AGPL-3.0（与 TabbyAPI 相同）
- Releases 里的草稿模型与 65K 提案头：Apache-2.0（与原模型相同）

详见 [LICENSE](LICENSE)。
