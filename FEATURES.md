# 特性说明

这里列出补丁里加入了哪些功能、分别用哪个环境变量开关，以及在作者机器上的实测效果。

- **测试机器**：Windows 10、RTX 4070 Ti 12GB（实测 PCIe 4.0 x4）、i5-12400F（6 核，AVX2 + AVX-VNNI）、32GB DDR4、NVMe SSD
- **测试模型**：Qwen4-35B-A3B 的 EXL3 4.22bpw 量化（256 选 8 MoE，以及后文提及的保浅压深 `LOD-K3` 进阶版），草稿模型为 5.0bpw 的 DFlash2
- 下文数字均为该机器实测结果，换硬件后会有差异，仅作参考。
- 除非注明“微量化”（如 `M7-2` FP8 残差、`4,4` KV 或 `M5-2` 预填 INT8），其余改动均保持严格数学无损（与原路径逐比特一致，或投机验证仍严格由主模型完成）。
- **默认值说明**：以下开关未设置时默认开启：`EXL3_MOE_INPROCESS`、`EXL3_MOE_FUSED_ROUTE_ISSUE`、`EXL3_MOE_MERGE_SORT`、`EXL3_MOE_RAW_ELASTIC`、`EXL3_MOE_ELASTIC_VRAM`、`EXL3_DFLASH2_GRAPH`、`EXL3_DFLASH2_SLICE_HEAD`、`EXL3_DSPARK_RHO`、`EXL3_GR_DECODE_MMA`、`EXL3_QSA_LAZY_RAM`、`EXL3_QSA_LAZY_POOLED`、`EXL3_QSA_VEGAS`、`EXL3_QSA_BULK_STAGE`、`EXL3_QSA_PREDEQ`、`EXL3_SESSION_SAM`、`EXL3_AUTOSPLIT_TRIM`、`EXL3_CPU_CACHE_PAGEABLE=auto`，以及 WDDM 下的 `EXL3_MOE_PROMOTE_STAGGER`（Windows 下 `EXL3_NGRAM_CACHE_MB` 默认 256）。需要关闭请显式设为 `0`。
- 以下新开关默认关闭（opt-in，零侵入）：`EXL3_GR_WEIGHT_QUANT`、`EXL3_PREFILL_ELASTIC_JUMBO`、`EXL3_RELAY_CACHE`、`EXL3_STLOADER_NOBUF`、`EXL3_MOE_PROMOTE_ADAPTIVE`、`EXL3_DRAFT_POLICY`、`EXL3_SWIFTSPEC_KV`、`EXL3_MAX_COUPLING`、`EXL3_DFLASH2_HOST_CB`、`EXL3_PREFILL_BOOST_CHUNK`、`EXL3_MOE_INT8_PREFILL`、`EXL3_QSA_KV_SYSMEM`、`NVFP4` KV。
- 各生产档位的实际组合见 `llama-swap.example.yaml`。

---

## 1. 投机解码（Speculative Decoding）

| 开关 | 作用与实测效果 |
| --- | --- |
| `EXL3_DRAFT_POLICY=2` | **DSpark 草稿长度调度**：根据草稿前缀累积存活率与实测离散步长成本表动态决定每轮草稿长度，替代固定长度。相比上一版策略，T=0 由 90.64 提至 96.19 T/s（中文 +8.66%），T=0.7 由 81.55 提至 83.34 T/s |
| `EXL3_DSPARK_RHO=1` | 在 DSpark 中改用在线长期速率 ρ 决策（`G - ρ·C` 代替 `G / C`），三温度下均有 +0.7%～+1.7% 净提升 |
| `EXL3_DRAFT_POLICY=1` | 较早的 Basalt 调度策略，留作对照 |
| `EXL3_MAX_COUPLING=1` | **最大耦合无损验证器（Maximal Coupling）**：T>0 时提升草稿接受率且严格保持目标采样分布不变。T=0.7 主力档由 89.04 提至 93.11 T/s（`E[L]` +13.9%，代码破百） |
| `EXL3_SWIFTSPEC_KV=1` + `EXL3_DFLASH2_SLICE_HEAD=1` | 将 DFlash2 的 5 层 KV 投影拆成 4 片，插入第 36～39 层 CPU MoE 合并前的 GPU 空闲空窗，`update_kv` 从 0.188 ms 降至 0.028 ms；T=0 由 93.20 提至 99.70 T/s |
| `EXL3_DFLASH2_GRAPH=1` | DFlash2 整段（5 层 + 采样）录成单张 CUDA Graph，草稿阶段发射空泡从 4.396 ms 降至 0.141 ms；支持 512K 滑窗尾切（SWA tail-trim） |
| `EXL3_DFLASH2_HOST_CB=1` | 将 DFlash2 的 242.5 MiB codebook 放入零拷贝锁页内存，腾出显存多驻留约 240 个热专家（移植并修复 PR #490） |
| `EXL3_REPO_SAM_DIRS=<目录>` | 用纯内存后缀自动机索引指定代码目录，与 DFlash2 草稿双重印证。284 文件 / 1.29M token 建索引用时 0.49 s，跨文件代码补全由 62.8～67.6 提至 90.2～103.4 T/s |
| `EXL3_SESSION_SAM=1` | 索引本会话已出现内容的后缀自动机，跨会话保留 |
| `EXL3_HYBRID_MATCH_MIN=6` | SAM 匹配器与 DFlash2 双重印证的最短匹配长度 |

另合入 30 层 GDN 投机回滚 C++ 批量发射（PR `#622 + #623`）与 `PLE_ngram` 投机验证单核融合快路径（`EXL3_PLE_FAST=1`，稳省 0.52 ms/轮）。

## 2. MoE 专家调度（CPU / GPU 混合）

模型每层 256 个专家中仅一部分常驻显存，其余在主机内存中由 CPU 计算：

| 开关 | 作用与实测效果 |
| --- | --- |
| `EXL3_MOE_INPROCESS=1` | 进程内 CPU MoE worker（PR #690），补齐 Windows 原生实现：线程级绑核、256 MiB arena 分块、2 MiB 大页对齐修复与 `timeBeginPeriod(1)` |
| `EXL3_MOE_PROMOTE_ADAPTIVE=1` | **自适应会话局部换槽 + 2-Hit 准入 + 稳态刹车（v0.2.0 新增）**：基于实时 GPU 专家命中率 `ema_hit` 自动调速——话题切换期以 `max_b=6`（可用 `EXL3_MOE_PROMOTE_MAX_BUDGET` 覆写）+ 2-Hit 过滤快速追入本会话热点专家，命中率 `>=93.5%` 后自动刹车至 `<=1` 次/轮以消除 PCIe/DDR4 双向争抢。实测中文小说后半单轮耗时从 23.74 降至 19.15 ms/r（-19.3%，82.0 T/s），中文技术后半 -18.0%，切回代码 +20.4%；仅建议 64 席以上档位开启（16 席 `eco` 保持关闭） |
| `EXL3_MOE_PROMOTE_STAGGER=1` | 将换槽 DMA 错峰拆入 L0～L34 的 CPU-MoE 等待空窗，避免阻塞 WDDM 队列 |
| `EXL3_MOE_STREAM_MIN_ROWS=96` | **中短增量追问路由阈值（v0.2.0 调优）**：默认 32 改为 96，让 32～95 tok 多轮短追问避开 PCIe 流式传输直走 CPU-MoE，纯前向提速 +23.7%～+26.9%，端到端 `+72 tok` TTFT 下降 7.9%，`>=128 tok` 无退化 |
| `EXL3_MOE_RAM_BUDGET_MB` / `EXL3_MOE_COLD_SLOTS` | **ColdPool**：内存不足以容纳全部冷专家时按需从 NVMe 读取。含 Win32 `OVERLAPPED` 多线程读盘、AVX2 repack（-31%）、2-bit LFU 淘汰及两遍扫描同波命中保护 |
| `EXL3_MOE_COLD_KE=1` | ColdPool 淘汰改用近似 Belady 保留分（持久衰减 × 读盘代价），省电档命中率 60.55% → 62.12%，速度 36.21 → 37.30 T/s |
| `EXL3_MOE_FUSED_ROUTE_ISSUE=1` | 40 层路由、发单与写 flag 合并为单 kernel，空闲时间 7.702 → 3.207 ms |
| `EXL3_MOE_MERGE_SORT=1` | 预填时冷热专家合并为单次 `argsort` |
| `EXL3_MOE_PINNED_MAX_MIB` | 锁页内存上限；配合 `run_tabby_managed.py` 动态内存余量检查，系统空闲内存不足时自动下调防卡顿 |
| `EXL3_MOE_RAW_ELASTIC=1` | **弹性显存**：后段热专家按 16 专家整块直调 `cudaMalloc/cudaFree`（0 WDDM 对齐浪费，绕过 PyTorch 池），支持运行中随时向 OS 归还与收回显存 |
| `EXL3_MOE_INT8_PREFILL=1` | INT8 Ragged MoE 预填核（PCIe x4 下受总线限制默认关闭，待 PCIe x16 启用） |
| `EXL3_EXPERT_STATS_DIR` | 专家热度档案目录（带防覆写 EMA 保护），可按题材分轨 |

底层内核与修复：
- **CPU 核**：修复 clang-cl 下 AVX-VNNI 非 VEX 降级，消除 `Rows=2/3` 内循环栈溢写，放开全 `m=1..4` Split-K 与保序 LPT 调度，36 冷专家提速 +9.2%～+27.4%。
- **GPU 核**：`GatedResidual` 解码 MMA 化（`EXL3_GR_DECODE_MMA`，40L `R=9..16` 由 12.6 → 2.1 ms）；移植上游 `f5dd6322` Tensor Core 2D Sylvester Hadamard（`sm_80+`，128 行阈值，`reconstruct_had` 提速 1.95×～3.95×）；合入上游 **`77fd6526`** 修复 CPU-split 下整行专家均在 CPU 侧时 `write_empty_row_chunk` 可能读到上一轮脏共享专家输出的竞态 bug。

## 3. 长上下文 KV 与预填（QSA，最长 512K）

| 开关 | 作用与实测效果 |
| --- | --- |
| `EXL3_QSA_KV_SYSMEM=1` | 分层 KV：热页驻显存，冷页驻主机锁页内存（PR #661） |
| `EXL3_QSA_LAZY_RAM=1` / `EXL3_QSA_LAZY_SOFT_PAGES` | 锁页 KV 池初始仅 16 页按需几何扩容，启动直省 2.3～2.9 GiB 内存；修复 Windows WDDM 15 GiB 锁页天花板与扩容旧引用滞留 OOM，设软页帽优先刷入二级池 |
| `EXL3_QSA_VEGAS=1` | 每层独立异步统计并钉扎长文热页（0 额外显存），128K 解码 67.78 → 73.85 T/s |
| `EXL3_QSA_BULK_STAGE=1` / `EXL3_QSA_BULK_STAGE_MAX_PAGES=2048` | 批量暂存冷 KV 上 GPU（扩展至支持 512K 2048 页），64K QSA 从 42.60 s 压至 3.87 s |
| `EXL3_QSA_PREDEQ=1` | `seq>=5120` 且显存充足时将 QSA KV 预反量化为 FP16，核提速 2.41×，含 256K/512K 64 MiB bitmap 透明子切分 |
| `EXL3_PREFILL_ELASTIC_JUMBO=1` | **弹性借显存 16K 巨块预填（v0.2.0 新增）**：当单次未缓存冷预填长度 `>=48K`（`EXL3_PREFILL_ELASTIC_MIN_TOKENS=49152`）时，自动借出 2.5G 热专家显存，临时切换 16K 大块 + INT8 预填 + 全量 FP16 QSA 预反量化，结束后毫秒级收回进入满速解码（含断连/异常自动回收护栏）。504K 整篇冷预填约 2.72 分钟（3,086 T/s），真实 HTTP 291K 跨悬崖端到端 85.5 s（3,409 T/s） |
| `EXL3_INT8_PREFILL_MAX_K=8` + `EXL3_PREFILL_SUB_CHUNK=16384` | **`M5-2` 预填解锁（v0.2.0 新增，微量化）**：让 30 层 GDN 的 `K=8` 投影走 INT8 Prefill 并与 16K 块对齐免重复切片，GDN 预填耗时 -29.7%，`64K@16K` 提速 +7.0% 至 3,865.5 T/s（16K 净 `ΔKL = +0.00325`，Decode 原精不受影响） |
| `EXL3_RELAY_CACHE=1` + `EXL3_RELAY_BRIDGE_TOKENS=512` | **`M5-3 RelayCaching` 非严格前缀页面拼接（v0.2.0 新增）**：为每页维护位置绑定哈希与非侵入后缀索引。当修改开头 System Prompt 或编辑文档中段（保持页对齐）时，跳过 90%～98% 后续页，仅重算改动页与 512 tok 桥接页即接入旧后缀 QSA 页与尾段 GDN checkpoint，原前缀链零污染且免除多余的弹性借还。64K 改 System Prompt 由 20.74 s 降至 1.13 s（18.4×），同新提示追问 0.37 s（55.7×） |
| `EXL3_PREFILL_BOOST_CHUNK=8192` | 独占预填时自动上探 8192 块（OOM 自动回退） |
| `EXL3_CPU_CACHE_PAGEABLE=auto` | 二级 KV 缓存改用普通可分页内存，0 MiB WDDM 锁页占用，支持 512 MiB 内存池 + 20 GB NVMe 瞬切 |

另含两项重要补丁：
- **解除 `qsa.py` `bsz>=2` CUDA Graph 假墙（v0.2.0 新增）**：移除 `prepare_bc_attn_sysmem` 的 `bsz==1` 写死限制，10 层 QSA 并发 `bsz=2` 从 **15.79 ms 降至 2.32 ms（6.8×）**，同时已放宽 query 上限至 16。
- **可选 `NVFP4` KV 格式（v0.2.0 留库）**：移植上游 PR `#690 f0650f1b` 并完成 QSA sysmem 适配；本机 Ada 上 16K 实测同体积（2.81 GiB/512K）下 `H32 + 4,4` 精度与速度均略优于 `NVFP4`，故 512K 档默认坚守 `4,4`。

## 4. 内存、显存瘦身与 I/O 保护

| 开关 / 特性 | 作用与实测效果 |
| --- | --- |
| `EXL3_STLOADER_NOBUF=1` | **Win32 多线程 `FILE_FLAG_NO_BUFFERING` 无缓冲直读（v0.2.0 新增）**：加载多 GB 模型时绕过 Windows Standby 文件页缓存（含 4K 零拷贝快路、4 MiB 对齐中转缓冲与非 4K EOF 尾部安全降级）。全 35B 前向 `logits_max_diff = 0.0`；传统 `fread` 会瞬间将 11.36 GiB 干净 Free&Zero 页榨干到 0.3 MiB 并灌入 +6.14 GiB Standby，开启后 Standby 零膨胀，加载完仍保留 9～10 GiB 干净物理页，保护后台软件与 2 MiB 连续大页 |
| `EXL3_GR_WEIGHT_QUANT=fp8`（或 `int8`） | **`M7-2` 全 81 处 `GatedResidual` 在线 8-bit 压缩（v0.2.0 新增，微量化）**：加载期毫秒级量化 `proj_h / upx_h`，无需改模型文件，立省约 **326 MiB 显存**（多塞 5～7 席 GPU 热专家），全模型净 `ΔKL` 仅 0.006～0.007（小于 A/A 噪声基底） |
| `EXL3_NGRAM_CACHE_MB` | **C++ 4-way 组相联 LFU + TinyLFU `NgramRowCache`（v0.2.0 合入上游 `5487ef0e`）**：取代原 Python/NumPy 直接映射表，抗单次长文预填扫描污染并消除 Python 锁开销（Windows 默认 256 MiB） |
| `EXL3_AUTOSPLIT_TRIM` / `EXL3_PREFILL_TRIM_MB` | 加载与预填后自动排干多余 PyTorch 缓存池，旗舰空闲显存由 1.2 GiB 提至 2.2+ GiB；修复 `proj_h` 75 MiB 零填充与双分配器重复囤积 |

> **进阶参考：自压保浅压深 `LOD-K3` 模型**（不包含在默认公开模板中）：将 4.22bpw 原精模型的 `L00–L07 / L39 / H8 / V8 / NG8` 保持原精，仅对深层 `L08–L38` 做单桶 `K=3` 二次量化（用 NTFS 硬链接共享其余文件），全模型净 `ΔKL ≈ 0.044`，无需改引擎代码即可在 12GB 卡塞入 112 席 GPU 热专家（`split=144`）、常驻内存压至 ~8.2～10 GiB、中文流式 ~70 T/s / 代码 ~120+ T/s。

## 5. TabbyAPI 部分（`patches/tabbyAPI.patch`）

| 功能 | 说明 |
| --- | --- |
| `POST /v1/model/vram/lend`、`/reclaim`、`GET /status` | 运行中临时向系统归还显存（实测 0.93 s 还约 4 GiB，3.61 s 收回，前缀缓存无损），`v0.2.0` 新增 `elastic_prefill` 实时状态与统计计数 |
| 识图自动微弹性 | 剩余显存低于 `EXL3_VISION_ELASTIC_MIN_FREE_MB` 时识图前自动借出 `EXL3_VISION_ELASTIC_LEND_MB`，识完即还 |
| `EXL3_VISION_LAZY_LOAD=1` / `EXL3_VISION_LAZY_UNLOAD=1` | 视觉塔真按需 0 MiB 懒加载，用完立即卸载，开机省约 1 GiB 内存 |
| 多轮前缀缓存 & 状态页 | 合入 PR `#537`（按 token 精确复用多轮 KV 与 GDN 状态）与 PR `#538`（真实预填计时与曲线平滑） |

## 6. 启动与管理脚本

| 文件 | 作用 |
| --- | --- |
| `LocalLLM_Tray.ps1` + `本地LLM开关.vbs` | 系统托盘程序：托管 llama-swap，平时 0 显存，按需加载、10 分钟闲置卸载；右键切换档位、暂停加载、开机自启 |
| `llama-swap.example.yaml` | 7 个基于公开 4.22bpw 主模型的完整档位：`qwen4-256k`、`qwen4-dflash`、`qwen4-dflash-512k`、`qwen4-dflash-lite`、`qwen4-lite`、`qwen4-eco`、`qwen4-mini` |
| `run_tabby_managed.py` | 启动前按实时可用内存自动护航锁页上限；空闲后按 `warm_start_prompts.json` 静音预热前缀缓存 |
| `stop_tabby_graceful.py` | 停机前先调用卸载接口，确保专家热度档案安全落盘 |
| `build_exllamav3.ps1` | Windows 本地编译脚本（含过长路径检测提示） |

---

## 尝试过但没有采用的方案（避坑清单）

这些方向在本机实测无净收益或存在明显副作用，记录在此以免重复踩坑：

- **Decode 期 GPU+DMA 并发帮 CPU 扛冷专家**：双通道 DDR4 共享内存控制器争抢拖慢 CPU 剩余专家 +18%～+86%，PCIe x4 净亏 -27%～-54%（折算 x16 仍倒亏）
- **`ECHO` 2 枝浅树投机验证**：在已开启 `M6-1` 最大耦合 + `DSpark` 动态缩窗的双边夹逼下，虽救回 17.2% 拒轮、抬升 `E[L]` +8.7%，但双枝验证开销吃掉全部收益，纯净 ABBA 吞吐落后于热态基线
- **`NVFP4` 替代 512K `4,4` KV**：同占 2.81 GiB/512K，无旋转 `NVFP4` 在 Ada 上精度（ΔPPL +0.389% vs +0.125%）与解码/8K 预填速度均小输于带 H32 旋转的 `4,4`
- **`lm_head` 无损 MIPS 剪枝**：2048D 球面残差过大仅可跳过 0.08%；4-bit 压缩冷词表涨 +1.08% PPL 仅换回 4.5 席专家
- **深层孪生冷专家替代**：256 专家真实输出高度正交（最大余弦仅 0.016～0.030），合并重归一化反涨 +6.96% PPL
- **DFlash2 单会话在线 LoRA TTT**：10 步仅 +0.17% 接受率，20 步过拟合反跌 -1% 且反传额外占 2.28 GiB 显存
- **PCIe x4 下 16K 预填加槽（`wslots=3/4` 或 `batch=32/48`）与双向换槽 `budget>=12`**：前者均略慢于 `w2_b24`，后者引发总线与内存争抢反噬
- **CPU 次热专家预解包成 INT8/INT16 存内存**：体积暴涨 2～4× 撞死 DDR4 带宽墙
- **`EXL3_MOE_SHARED_STREAM=1` / SwiftSpec 多流并发 / `top_k` 16→32 / 同挂 MTP+DFlash2 / `sparse_draft_head`**：在本机 12GB WDDM 环境下同步税或显存代价均大于收益
