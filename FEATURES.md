# 特性说明

这里列出补丁里加了哪些功能、分别用哪个环境变量开关，以及在作者机器上的实测效果。

- **测试机器**：Windows 10、RTX 4070 Ti 12GB（PCIe 4.0 x4）、i5-12400F（6 核，AVX2 + AVX-VNNI）、32GB DDR4、NVMe SSD
- **测试模型**：Qwen4-35B-A3B 的 EXL3 4.22bpw 量化（256 选 8 MoE），草稿模型是 5.0bpw 的 DFlash2
- 下文数字都是这台机器上测出来的，换硬件后结果会不同，只能当作参考。
- 除非特别说明，下面的改动都不改变输出（与原路径逐比特一致，或者验证仍由主模型完成）。
- **注意：新开关的默认值不统一。** 下面这些不设置也是开启的：`EXL3_MOE_INPROCESS`、`EXL3_MOE_FUSED_ROUTE_ISSUE`、`EXL3_MOE_MERGE_SORT`、`EXL3_MOE_RAW_ELASTIC`、`EXL3_MOE_ELASTIC_VRAM`、`EXL3_DFLASH2_GRAPH`、`EXL3_DFLASH2_SLICE_HEAD`、`EXL3_DSPARK_RHO`、`EXL3_GR_DECODE_MMA`、`EXL3_QSA_LAZY_RAM`、`EXL3_QSA_LAZY_POOLED`、`EXL3_QSA_VEGAS`、`EXL3_QSA_BULK_STAGE`、`EXL3_QSA_PREDEQ`、`EXL3_SESSION_SAM`、`EXL3_AUTOSPLIT_TRIM`、`EXL3_CPU_CACHE_PAGEABLE=auto`，以及 WDDM 下的 `EXL3_MOE_PROMOTE_STAGGER`。要关掉就显式设成 `0`。其余开关（`EXL3_DRAFT_POLICY`、`EXL3_SWIFTSPEC_KV`、`EXL3_MAX_COUPLING`、`EXL3_DFLASH2_HOST_CB`、`EXL3_PREFILL_BOOST_CHUNK`、`EXL3_MOE_INT8_PREFILL`、`EXL3_QSA_KV_SYSMEM` 等）默认关闭。
- 生产配置里每一档具体开了哪些，见 `llama-swap.example.yaml`。

---

## 1. 投机解码（Speculative Decoding）

| 开关 | 作用 |
| --- | --- |
| `EXL3_DRAFT_POLICY=2` | **DSpark 草稿长度调度**：用“草稿前缀累积存活率”和实测的每步成本表决定每轮草稿写多长，代替固定长度。和上一版策略相比，T=0 时从 90.64 提到 96.19 T/s（中文 +8.66%），T=0.7 时从 81.55 提到 83.34 T/s |
| `EXL3_DSPARK_RHO=1` | 在 DSpark 中改用在线长期速率 ρ 做决策（`G - ρ·C` 代替 `G / C`），三个温度下都有 0.7%～1.7% 的提升 |
| `EXL3_DRAFT_POLICY=1` | 较早的 Basalt 调度策略，留作对照 |
| `EXL3_MAX_COUPLING=1` | 最大耦合验证器（Maximal Coupling），T>0 时提高草稿接受率，输出分布不变 |
| `EXL3_SWIFTSPEC_KV=1` + `EXL3_DFLASH2_SLICE_HEAD=1` | 把 DFlash2 的 5 层 KV 投影切成 4 小片，塞进第 36～39 层 CPU MoE 合并前的 GPU 空闲时段，`update_kv` 从 0.188 ms 降到 0.028 ms。T=0 时从 93.20 提到 99.70 T/s |
| `EXL3_DFLASH2_GRAPH=1` | DFlash2 整段（5 层 + 采样）录成一张 CUDA Graph，草稿阶段的发射空闲从 4.396 ms 降到 0.141 ms |
| `EXL3_DFLASH2_HOST_CB=1` | DFlash2 的 242.5 MiB codebook 放到零拷贝锁页内存，省下的显存可以多放约 240 个热专家（移植并修复了 PR #490） |
| `EXL3_REPO_SAM_DIRS=<目录>` | 用后缀自动机索引指定代码目录，和 DFlash2 草稿互相印证。284 个文件、1.29M token 建索引用时 0.49 s。跨文件代码补全从 62.8～67.6 提到 90.2～103.4 T/s |
| `EXL3_SESSION_SAM=1` | 同样的后缀自动机，但索引的是本次会话已经出现过的内容，跨会话保留 |
| `EXL3_HYBRID_MATCH_MIN=6` | 上面两个匹配器生效的最短匹配长度 |

另外合入了 30 层 GDN 投机回滚的 C++ 批量发射（PR #622 + #623）：只有一个作业时才切分，回滚合成一次调用。

## 2. MoE 专家调度（CPU / GPU 混合）

模型的 256 个专家里，只有一部分常驻显存，其余在内存里用 CPU 计算。下面的改动都是围绕这一点做的。

| 开关 | 作用 |
| --- | --- |
| `EXL3_MOE_INPROCESS=1` | 进程内 CPU MoE worker（PR #690）。补丁里补了 Windows 原生实现：线程级绑核、256 MiB arena 分块、`timeBeginPeriod(1)` |
| `EXL3_MOE_RAM_BUDGET_MB` / `EXL3_MOE_COLD_SLOTS` | **ColdPool**：内存不够放下全部冷专家时，按需从磁盘读入。补丁增加了 Win32 `OVERLAPPED` 多线程读盘、AVX2 向量化 repack（耗时 -31%）、2-bit LFU 淘汰，以及同一波次的命中保护（防止刚读进来的专家被同波挤掉） |
| `EXL3_MOE_COLD_KE=1` | ColdPool 淘汰策略改用近似 Belady 的保留分（持久衰减 × 读盘代价）。命中率从 60.55% 提到 62.12%，省电档速度从 36.21 提到 37.30 T/s |
| `EXL3_MOE_FUSED_ROUTE_ISSUE=1` | 40 层的路由、发单、写 flag 合成一个 kernel，空闲时间从 7.702 ms 降到 3.207 ms |
| `EXL3_MOE_MERGE_SORT=1` | 预填时冷热专家合并成一次 `argsort` |
| `EXL3_MOE_PINNED_MAX_MIB` | 锁页内存上限。配合启动脚本里的内存余量检查：空闲内存不够时自动压低，防止系统卡死 |
| `EXL3_MOE_RAW_ELASTIC=1` | **弹性显存**：后段专家用 `cudaMalloc/cudaFree` 直接分配（绕过 PyTorch 缓存池），可以随时还给系统。见下面 TabbyAPI 的 `/v1/model/vram/*` 接口 |
| `EXL3_MOE_PROMOTE_STAGGER=1` | 错开冷专家提升的 DMA 时机，避免和解码争抢 WDDM 队列 |
| `EXL3_MOE_INT8_PREFILL=1` | INT8 Ragged MoE 预填 kernel（实验性，PCIe x4 下没有收益，默认关闭） |
| `EXL3_EXPERT_STATS_DIR` | 专家热度档案保存位置。可以按题材分开（中文、代码），加载时按热度决定哪些专家常驻显存 |

CPU kernel 方面：AVX-VNNI 路径修复了 clang-cl 降级成非 VEX 指令的问题，消除了 `Rows=2/3` 内循环的栈溢写，`m=1..4` 全部支持 Split-K 与 LPT 调度。36 个冷专家的计算提速 9.2%～27.4%。

GPU 方面：`GatedResidual` 解码改成 `mma.sync m16n8k16`（`EXL3_GR_DECODE_MMA`），40 层 `R=9..16` 从约 12.6 ms 降到约 2.1 ms。

## 3. 长上下文 KV（QSA，最长 256K）

| 开关 | 作用 |
| --- | --- |
| `EXL3_QSA_KV_SYSMEM=1` | 分层 KV：热页在显存，其余在锁页内存（PR #661） |
| `EXL3_QSA_LAZY_RAM=1` | 内存 KV 池按需扩容，不在启动时一次性分配 2.4 GB，启动省 2.3～2.9 GiB 内存。还修复了 Windows WDDM 锁页 15 GiB 上限导致扩容失败的问题 |
| `EXL3_QSA_LAZY_SOFT_PAGES` | 扩容的软上限页数 |
| `EXL3_QSA_VEGAS=1` | 每层独立统计热页，异步把常用页钉在显存里，不额外占显存。128K 解码从 67.78 提到 73.85 T/s |
| `EXL3_QSA_BULK_STAGE=1` | 预填时把冷 KV 批量搬到 GPU 再计算。64K 的 QSA 部分从 42.60 s 降到 3.87 s |
| `EXL3_QSA_PREDEQ=1` | 长序列（默认 ≥5120）且显存够时，把 QSA KV 预先反量化成 FP16，kernel 快 2.41 倍 |
| `EXL3_PREFILL_BOOST_CHUNK=8192` | 预填时在显存允许的情况下自动加大分块，OOM 时回退。原生 MTP 草稿下自动不启用（WDDM 会静默换页，反而变慢） |
| `EXL3_CPU_CACHE_PAGEABLE=auto` | 二级 KV 缓存改用普通可分页内存，不占 WDDM 锁页额度 |

预填速度合计：64K 冷启动 3,380 T/s，128K 为 3,365 T/s（改动前分别约 2,340 和 2,270）。

另外修复了 `prepare_bc_attn_sysmem` 只支持 8 个 query 的限制（放宽到 16，和 C++ 端一致），避免草稿长度超过 8 时每轮 10～20 次同步等待。

## 4. 内存与显存瘦身

- `EXL3_AUTOSPLIT_TRIM`、`EXL3_PREFILL_TRIM_MB`、`EXL3_RECURRENT_POOL_FREE_MB`：加载和预填后释放多余的缓存。旗舰档空闲显存从 1,239 MiB 增加到 2,162 MiB
- `EXL3_NGRAM_CACHE_MB`：N-gram 表的直接映射内存缓存（PR #660）
- 修复了几处显存、内存泄漏，以及 `cudaMalloc` 之前没有清空 PyTorch 空闲池导致的双分配器重复占用

## 5. TabbyAPI 部分（`patches/tabbyAPI.patch`）

| 功能 | 说明 |
| --- | --- |
| `POST /v1/model/vram/lend`、`/reclaim`、`GET /status` | 把一部分显存临时还给系统（比如要开游戏、跑绘图），用完再收回。实测 0.93 s 归还约 4 GiB，3.61 s 收回，前缀缓存保留 |
| 识图自动借显存 | 剩余显存低于 `EXL3_VISION_ELASTIC_MIN_FREE_MB` 时，处理图片前临时借 `EXL3_VISION_ELASTIC_LEND_MB`，处理完归还 |
| `EXL3_VISION_LAZY_LOAD=1` / `EXL3_VISION_LAZY_UNLOAD=1` | 视觉塔第一次收到图片时才加载，闲置后卸载。开机省约 1 GiB 内存 |
| 多轮前缀缓存 | 合入 PR #537：按 token 精确复用多轮对话的 KV 和 GDN 状态 |
| 状态页 | 合入 PR #538：记录真实的预填开始时间，预填曲线平滑显示 |

## 6. 启动与管理脚本

| 文件 | 作用 |
| --- | --- |
| `LocalLLM_Tray.ps1` + `本地LLM开关.vbs` | 系统托盘程序：后台运行 llama-swap，默认不加载模型（0 显存），收到请求时自动加载，10 分钟无请求自动卸载。右键菜单可以切换档位、暂停自动加载、设置开机启动 |
| `llama-swap.example.yaml` | 6 个档位：主力（原生 MTP）、旗舰（DFlash2）、省内存旗舰、轻量 128K、游戏共存（约 6.8G 显存）、最省（约 5.9G 显存） |
| `run_tabby_managed.py` | 启动 TabbyAPI 前检查空闲内存，必要时压低锁页上限；启动后在空闲时用 `warm_start_prompts.json` 预热前缀缓存 |
| `stop_tabby_graceful.py` | 停止前先请求卸载模型，确保专家热度档案写回磁盘 |
| `build_exllamav3.ps1` | Windows 下编译 ExLlamaV3（MSVC + CUDA + clang-cl） |

---

## 尝试过但没有采用的方案

这些在测试机上没有收益或者有副作用，记下来免得重复尝试：

- CPU 次热专家预先解包成 INT8/INT16 存内存：体积变成 2～4 倍，被内存带宽限制，反而更慢
- 生产环境开 `EXL3_MOE_SHARED_STREAM=1`：CPU MoE 为主的情况下，跨流同步的开销大于收益
- SwiftSpec 多流并发：Windows 下设备锁争用，收益被抵消
- DFlash2 `top_k` 从 16 改到 32：接受长度只从 1.992 涨到 2.038，每轮多 1.16 ms
- 12GB 显存同时放原生 MTP 和 DFlash2 两个草稿模型：显存不够，两边都变慢
- `sparse_draft_head`：省 1.03 ms 但多占 562 MiB 显存
