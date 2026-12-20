# 特性说明

这里列出补丁里加入了哪些功能、分别用哪个环境变量开关，以及在作者机器上的实测效果。

- **现役测试机器**：Windows 10、RTX 4070 Ti 12GB（PCIe 4.0 x16）、i5-14600KF（14 核 20 线程，AVX2 + AVX-VNNI）、32GB DDR4、NVMe SSD（注：`v0.1.0` / `v0.2.0` 早期各专项数字测于升级前的 `i5-12400F` + `PCIe 4.0 x4` 平台；`v0.3.0` 新增项与正常 `T=1.0` 综合成绩测于现役平台）
- **测试模型**：Qwen4-35B-A3B 的 EXL3 4.22bpw 量化（256 选 8 MoE，以及后文提及的保浅压深 `LOD-K3` 进阶版），草稿模型为 5.0bpw 的 `DFlash2-CN-V3`（v0.3.4 新增，完全兼容原 `DFlash2-CN-V2`）
- 下文数字均为该机器实测结果，换硬件后会有差异，仅作参考。
- 除非注明“微量化”（如 `M7-2` FP8 残差、`4,4` KV 或 `M5-2` 预填 INT8），其余改动均保持严格数学无损（与原路径逐比特一致，或投机验证仍严格由主模型完成）。
- **默认值说明**：以下开关未设置时默认开启：`EXL3_MOE_INPROCESS`、`EXL3_MOE_FUSED_ROUTE_ISSUE`、`EXL3_MOE_MERGE_SORT`、`EXL3_MOE_RAW_ELASTIC`、`EXL3_MOE_ELASTIC_VRAM`、`EXL3_MOE_PROMO_FAST`（`EXL3_MOE_PROMOTE_MAX_BUDGET=8`）、`EXL3_MOE_PROMO_BATCH=1`、`EXL3_MOE_DECODE_BOOST_SLOTS=12`（`EXL3_MOE_DECODE_BOOST_YIELD_TOKENS=1536`）、`EXL3_MOE_CPU_PRIO=1`、`EXL3_MOE_CPU_HYBRID_THRESH=72`、`EXL3_DRAFT_AHEAD=1`、`EXL3_MC_FAST`、`EXL3_EMBED_CACHE_MB=64`、`EXL3_QSA_FAST_PREP`（`EXL3_QSA_VEGAS_STRIDE=4`）、`EXL3_QSA_PACKED_FEWQ=1`、`EXL3_DFLASH2_GRAPH`、`EXL3_DFLASH2_SLICE_HEAD`、`EXL3_DSPARK_RHO`（`EXL3_DSPARK_LONG_CTX=8192`、`EXL3_DSPARK_XLONG_CTX=24576`）、`EXL3_GR_DECODE_MMA`、`EXL3_QSA_LAZY_RAM`、`EXL3_QSA_LAZY_POOLED`、`EXL3_QSA_VEGAS`、`EXL3_QSA_BULK_STAGE`、`EXL3_QSA_PREDEQ`、`EXL3_SESSION_SAM`、`EXL3_AUTOSPLIT_TRIM`、`EXL3_CPU_CACHE_PAGEABLE=auto`、`EXL3_GDN_VSPLIT=auto`、`EXL3_RECURRENT_ASYNC_STASH=1`（`EXL3_RECURRENT_PINNED_SLAB_MB=128`）、`EXL3_VRAM_BACKING_GUARD=1`（仅在开启 `EXL3_RELEASE_VRAM_COMMIT=1` 时生效）；Windows 下 `EXL3_NGRAM_CACHE_MB` 默认 `256`，`EXL3_MAX_COUPLING_TEMP_SCALE` 默认 `0.8`，`EXL3_PREFILL_8K_MIN_FREE_MB=1350` / `EXL3_PREFILL_6K_MIN_FREE_MB=750`，`EXL3_MOE_PROMOTE_STAGGER` 默认 `0`；TabbyAPI 侧当 `EXL3_RELAY_CACHE=1` 时默认自动开启 `EXL3_SYSTEM_PAGE_ALIGN=256`。需要关闭请显式设为 `0`。
- 以下开关默认关闭（opt-in，零侵入）：`EXL3_ASYNC_THREAD`（`1`/`prefill` 为 Windows WDDM 推荐混合异步预填模式，模板全档已显式开启；`all` 为全量后台线程模式）、`EXL3_DRAFT_PROPOSAL_HEAD`、`EXL3_DRAFT_CTX_RING`、`EXL3_BURST_EDIT`、`EXL3_RELEASE_VRAM_COMMIT`、`EXL3_WDDM_RESERVE_VRAM`、`EXL3_WDDM_PAST_BUDGET`、`EXL3_MOE_WDDM_FLUSH`、`EXL3_MOE_POOL_UMWAIT`、`EXL3_MOE_BUFFERED_RECLAIM`、`EXL3_MOE_CPU_VNNI_PAIR`、`EXL3_MOE_CPU_VNNI_PREFETCH`、`EXL3_MOE_CPU_JOIN`、`EXL3_MOE_COLD_BOUND_REFS`、`EXL3_GR_WEIGHT_QUANT`、`EXL3_PREFILL_ELASTIC_JUMBO`、`EXL3_RELAY_CACHE`、`EXL3_STLOADER_NOBUF`、`EXL3_MOE_PROMOTE_ADAPTIVE`、`EXL3_DRAFT_POLICY`、`EXL3_SWIFTSPEC_KV`、`EXL3_MAX_COUPLING`、`EXL3_DFLASH2_HOST_CB`、`EXL3_PREFILL_BOOST_CHUNK`、`EXL3_MOE_INT8_PREFILL`、`EXL3_QSA_KV_SYSMEM`、`NVFP4` KV。
- 各生产档位的实际组合见 `llama-swap.example.yaml`。

---

## 1. 投机解码（Speculative Decoding）

| 开关 | 作用与实测效果 |
| --- | --- |
| `EXL3_DRAFT_PROPOSAL_HEAD=<路径>` | **独立 `65K 4-bit` 无损草稿提案头 v2（v0.3.2 补齐全部 33 控制符）**：用仅占 `+64.63 MiB` VRAM 的中英高频 65,536 词表 EXL3 4-bit 压缩头专责草稿候选生成（单张 CUDA Graph 内零同步执行），目标验证侧始终走完整 248K 原 `lm_head`，保持 100% 严格无损（50K 双针逐位一致）。冷 L2 微基准提速 5.8×（`1,175～1,230 → 205～210 µs`），单轮约省 `1.9 ms/r`；v2 强制纳入全部 33 个 `added_tokens`（`<tool_call>`、`</tool_call>`、`<tool_response>`、`</tool_response>`、`<|fim_*|>` 等，借鉴 `SpecForge#1377`），Agent 工具调用 + FIM 场景相对 v1 再提速 **`+8.55%`**（`118.92 → 129.09 T/s`，其中 `Agent_ToolResponse_Chain +19.6%`）；若指定文件不存在自动平滑回退到目标 `lm_head` |
| `EXL3_DRAFT_CTX_RING=1` | **65K 提案头 1024 行动态上下文 OOV 环（v0.3.2 新增）**：仅占 `+4.0 MiB` 静态 GPU 地址（CUDA Graph 安全，`bytearray` 掩码 `O(1)` 录入），将 prompt 与前文中出现过的超纲生僻专名/代码标识符自动纳入草稿候选覆盖。生僻专名与 CUDA 代码 OOV 基准提速 **`+9.6%`**（`100.75 → 110.40 T/s`，`E[L] +11.5%`），常规 4 题零回退 |
| `EXL3_BURST_EDIT=1` + `EXL3_HYBRID_AGREE_K=4` + `EXL3_BURST_SKIP_DRAFT=1` | **严格无损 `BurstEdit` 宽验证爆发状态机（v0.3.2 新增，配 `hybrid_draft_tokens: 15`）**：实测 `M=1..32` 宽验证拐点锁定 `M=16 (draft=15)` 为 GDN/QSA/GR 快核共同上限；通过 `agree_k=4` 冷启印证 + 连胜期跳过 DFlash2 前向（省 `1.6～2.0 ms/r`）+ `_coupling_round=None` 零选偏严格无损验证。正常 `T=1.0` 对称 ABBA 实测代码重构 **`150.53 → 192.81 T/s`（`+28.1%`，单趟峰值 `221.68 T/s`）**，文档复述 **`145.93 → 169.96 T/s`（`+16.5%`）**，常规 4 题零回退 |
| `EXL3_DRAFT_POLICY=2` + `EXL3_DSPARK_LONG_CTX=8192` + `EXL3_DSPARK_XLONG_CTX=24576` | **DSpark 三档上下文成本调度（v0.3.5 升级 `BOOST-12` + `UltraLong`）**：根据草稿前缀累积存活率与 9 点经验步长成本曲线（覆盖 `t=1..9 / W=0..8`）动态决策草稿长度。v0.3.5 将在线成本状态拆分为 **`Short (<8K)` / `MidLong (8K..24K)` / `UltraLong (>=24K)`** 三套完全隔离的等效坐标无偏 RLS 模型（避免长文 `R=1→2` 阶跃与 `>=24K` Vegas 换页斜率污染短文或把 16K 压窄在 `W=2`）。对称 ABBA 实测 Long-16K 窗口由 `2.90 → 5.14`、吞吐 **`115.36 → 124.54 T/s (+7.96%)`**，Long-32K/64K 精准收敛单轮延迟分别降 `-0.74 / -0.32 ms/r`，128K 实测解码达 **`129.90 T/s`**（设为 `EXL3_DSPARK_LONG_CTX=0` 可退回单模型） |
| `EXL3_DSPARK_RHO=1` | 在 DSpark 中改用在线长期速率 ρ 决策（`G - ρ·C` 代替 `G / C`），三温度下均有 +0.7%～+1.7% 净提升 |
| `EXL3_DRAFT_POLICY=1` | 较早的 Basalt 调度策略，留作对照 |
| `EXL3_MAX_COUPLING=1` + `EXL3_MC_FAST=1` | **最大耦合无损验证器 + 单 Warp 融合 CUDA 核（v0.3.3 新增 `EXL3_MC_FAST=1` 默认开启）**：T>0 时提升草稿接受率且严格保持目标采样分布不变。v0.3.3 新增单 Warp 融合验证核 `ext.maximal_coupling_verify_topk` 并将 DFlash2 每轮双 D2H 合并进预分配 pinned 缓冲，通过 20,000 次蒙特卡洛 Leviathan 无偏分布校验，核级 `M=3/5/8/16` 提速 **`4.47× / 3.72× / 3.43× / 1.74×`**（`309→69 µs` 等）；单项对称 ABBA 实测 STD **`+2.91% (-1.03 ms/r)`**、BurstEdit **`+5.16%`**。叠加 v0.3.3 全套优化后，正常 `T=1.0, top_p=0.95, top_k=20`（完整自然思考）短文均速达 **`128.67 T/s`（`18.93 ms/r`）**，中文思考峰值 `158.36 T/s` |
| `EXL3_MAX_COUPLING_TEMP_SCALE` | 最大耦合草稿提案温度缩放系数，默认 `0.8`（6.1 万 token 多 Seed 对称 ABBA 证实 `0.80` 在 `top_k=20` 下优于 `0.85/0.90`）。在现役 `DFlash2-CN-V2` + `T=1.0` 下，8 趟对称 ABBA（4.1 万 token）显示设为 `0.55` 可获得约 **+1.0%** 的可复现无损微调收益（`113.48 → 114.67 T/s`），模板保持默认 `0.8`，按需自选 |
| `EXL3_SWIFTSPEC_KV=1` + `EXL3_DFLASH2_SLICE_HEAD=1` | 将 DFlash2 的 5 层 KV 投影拆成 4 片，插入第 36～39 层 CPU MoE 合并前的 GPU 空闲空窗，`update_kv` 从 0.188 ms 降至 0.028 ms；T=0 由 93.20 提至 99.70 T/s |
| `EXL3_DRAFT_AHEAD=1` | **双缓冲异步前瞻起草 `AsyncDraftAhead` + DFlash2 单行锚点 Graph 快路径（v0.3.4 新增，默认开启）**：在验证读出接受数后立刻在独立第二缓冲发射下一轮 DFlash2 草稿前向，与上层 SSE 序列化、状态簿记及 `rolls_checkpoint()` 页边界检查重叠；同步将 `dflash2.py` 图命中路径改为单行 `s_in[:, :1]` 写入并缓存 `_draft_has_full_attn`。`T=0.0` 4/4 题材逐比特一致（`hits=193, drops=0`）；4 趟对称 ABBA 实测 STD **`19.16 → 18.65 ms/r`（`133.62 → 136.74 T/s`, `+2.34%`）**、模拟 250 µs TabbyAPI SSE 回调 **`21.69 → 20.41 ms/r`（归一化 `+6.27%`）**、BurstEdit `-0.66 ms/r`。内置全区间 `range(spec_acc_len)` 跨页/1/256 SWA ring-shift 守卫、`PairedState.stash()` 源头断言及错位 `.rs` 检查点自动清理自愈 |
| `DFlash2-CN-V3` 草稿模型（v0.3.4 新增） | **精确 $-\nabla E[L]$（`e2e_tv`）端到端精炼草稿模型（`Qwen4-35B-A3B-Dflash2-CN-V3-EXL3-5.0bpw`，Apache-2.0）**：参考 `SpecForge#1351` 在 CN-V2 BF16 基础上打通 Backbone 到 Selector 端到端梯度精炼并量化为 EXL3 5.0bpw（`403.53 MiB`），零额外推理开销。14 题未见 OOD 4 趟对称 ABBA（19,968 tok）4/4 严格分离胜出：`132.90 → 134.91 T/s (+1.51%)`、`E[L] 2.6712 → 2.7550 (+3.13%)`，中文 10 题 `CN_EL 2.5292 → 2.6602 (+5.18%)`、`T1 67.34% → 69.34%` |
| `EXL3_DFLASH2_GRAPH=1` | DFlash2 整段（5 层 + 采样）录成单张 CUDA Graph，草稿阶段发射空泡从 4.396 ms 降至 0.141 ms；支持 512K 滑窗尾切（SWA tail-trim）。**v0.3.4 修复 CUDAGraph × `g_tensor_cache.drop_all()` 释后写（CUDA IMA）**：`GTensorCache.drop_tag()` 递增代际号 `gen` 纳入图键，且捕获期强引用保活 `g_tensor_cache` scratch 张量，彻底根治同会话中途加载/卸载视觉塔后重放草稿图踩中悬空指针崩溃 |
| `EXL3_DFLASH2_HOST_CB=1` | 将 DFlash2 的 242.5 MiB codebook 放入零拷贝锁页内存，腾出显存多驻留约 240 个热专家（移植并修复 PR #490） |
| `EXL3_REPO_SAM_DIRS=<目录>` | 用纯内存后缀自动机索引指定代码目录，与 DFlash2 草稿双重印证。284 文件 / 1.29M token 建索引用时 0.49 s，跨文件代码补全由 62.8～67.6 提至 90.2～103.4 T/s |
| `EXL3_SESSION_SAM=1` | 索引本会话已出现内容的后缀自动机，跨会话保留 |
| `EXL3_HYBRID_MATCH_MIN=6` | SAM 匹配器与 DFlash2 双重印证的最短匹配长度 |

另合入 30 层 GDN 投机回滚 C++ 批量发射（PR `#622 + #623`）、**`EXL3_GDN_VSPLIT=auto` 自适应单 Warp GDN 核（v0.3.2 默认启用：`seqlen>=6` 走 `V_SPLIT=16` 单 Warp 零 `__syncthreads()` 全 shuffle 归约 + `bf16x2` 向量读，512 CTA 填满 60 SM；`seqlen<=5` 走 `V_SPLIT=8`；30L CUDA Graph 微基准 `q=8 +17.5% (-64.9 µs)` / `q=16 +27.5% (-149.6 µs)`，bf16 误差精确 `0.000e+00`，端到端常规 4 题 ABBA **`114.84 → 117.71 T/s (+2.50%)`**）**、`dflash2_selector_walk_kernel` 512 B 栈溢出归零（`0 B`，含 `tools/audit_ptx.py` PTX 零溢出门禁）、`PLE_ngram` 投机验证单核融合快路径（`EXL3_PLE_FAST=1`，稳省 0.52 ms/轮），以及 **纯 Python DMTP 引擎支持**（留库可选：DFlash2-HC + 原生 MTP 前缀、单张 CUDA Graph 4.42× 与 `kv_only` 7.98×，支持与 65K 提案头联用；12GB 主力档默认仍采用单阶段 `DFlash2-CN-V2 + DSpark`）。

## 2. MoE 专家调度（CPU / GPU 混合）与运行期 LoRA

模型每层 256 个专家中仅一部分常驻显存，其余在主机内存中由 CPU 计算：

| 开关 | 作用与实测效果 |
| --- | --- |
| `EXL3_MOE_INPROCESS=1` | 进程内 CPU MoE worker（PR #690），补齐 Windows 原生实现：线程级绑核、256 MiB arena 分块、2 MiB 大页对齐修复与 `timeBeginPeriod(1)` |
| `EXL3_MOE_CPU_VNNI_PAIR=1` + `EXL3_MOE_CPU_VNNI_PREFETCH=1` + `EXL3_MOE_CPU_JOIN=1` + `EXL3_MOE_COLD_BOUND_REFS=1` | **CPU MoE 三合一加速与冷引用绑定（v0.3.0 新增）**：AVX-VNNI 成对累加、数据预取与尾同步合并，5 类测试全胜净提速 `+1.8%～+4.7%`，严格无损 |
| `EXL3_MOE_BUFFERED_RECLAIM=1` | **弹性借显存缓冲归还（v0.3.0 新增，含 `p8_restore_only`）**：弹性 16K 预填或手动借显存结束后，将热专家归还耗时从 `17.09 s` 压至 `2.26 s`（**7.57×**），3 篇长文 TTFT 篇均省 `5.26 s` |
| `EXL3_MOE_PROMO_FAST=1` | **融合 MoE 换槽传输核与 C++ 零税化换槽全栈（v0.3.3 新增，默认开启）**：单次调用 `exl3_moe_promo_transfer` 完成 4 种 trellis 布局双向转换与 aux D2D，搭配 128 槽无计时事件池（单次主机发射 `promote 37.3 / demote 44.2 µs`）、单 Warp 着陆核 `exl3_moe_land_maps`（`146.0 → 4.2 µs, 34.5×`）、池化快照衰减、零分配 C++ 换槽规划器 `exl3_moe_promote_decide_cpu`（200/200 随机压测逐项等价，`198.2 → 40.4 µs, 4.9×`）及静态指针缓存（卸载与弹性借还自动失效防悬空）。实机剖析热路径 `land 249→58.5 / decide 455.5→239.7 / launch_op 555.2→423.1 µs/r`；传输核单项 ABBA 提速 **`+7.60%`（`113.60 → 122.23 T/s, -1.75 ms/r`）**，真机 2,092 次 promote / 2,076 次 demote 逐字节校验零损坏 |
| `EXL3_MOE_PROMOTE_ADAPTIVE=1` | **自适应会话局部换槽 + 2-Hit 准入 + 稳态刹车**：基于实时 GPU 专家命中率 `ema_hit` 自动调速——话题切换期在 v0.3.3 中以默认 `max_b=8`（可用 `EXL3_MOE_PROMOTE_MAX_BUDGET` 覆写，搭配 `EXL3_MOE_PROMO_FAST=1` 后实机 GPU 命中率由 `83.2%` 提至 **`88.04%`**，STD 单趟达 **`133.39 T/s / 19.11 ms/r`**）+ 2-Hit 过滤快速追入本会话热点专家，命中率 `>=93.5%` 后自动刹车至 `<=1` 次/轮以消除总线争抢；仅建议 64 席以上档位开启（16 席 `eco` 保持关闭） |
| `EXL3_MOE_PROMO_BATCH=1` + `EXL3_MOE_PROMOTE_STAGGER=0` | **`BOOST-13` 避让 CPU 窗 + Warp-per-Tile 合并批换槽核（v0.3.4 新增，默认 `BATCH=1, STAGGER=0`）**：将换槽 DMA 从 `L0..L15` CPU MoE DDR4 满载期挪回验证后纯 CPU 空闲窗，并将 `moe_promo_xform_kernel` 改写为 2048 B 共享内存 128B 合并突发读写 + 单核批转置 `exl3_moe_promo_batch_transfer`（转置核 `386.4 → 55.3 µs` [`7.0×`, `455 GB/s`]，4p+4d 批 GPU `1,018.6 → 716.7 µs` / Host `378.2 → 81.8 µs`，`sm_89` 0 B 栈溢出，`5,088` 次真机 `PROMOTE_VERIFY=1` 零损坏）。4 趟对称 ABBA 将 `moe_40L_cuda` 由 `11.82 → 10.28 ms (-1.54 ms)`，STD **`130.81 → 133.69 T/s (+2.20%)`**。仅 PCIe x4 窄总线可手动设 `EXL3_MOE_PROMOTE_STAGGER=1` 错峰 |
| `EXL3_MOE_DECODE_BOOST_SLOTS=12` | **`BOOST-03` 零磁盘弹性解码增益热槽（v0.3.4 新增，v0.3.5.1 补齐 DXGI 留白帽，v0.3.5.2 调宽 init 留白至 224 MiB，默认 12 席/层，自动排除 ColdPool 与低显存共存档）**：`model.load()` 预留最多 12 个零 `trellis` 显存空壳槽位，全部组件加载完毕后在安全显存底线（默认 `EXL3_MOE_DECODE_BOOST_NVML_FLOOR_MB=480`、`EXL3_MOE_DECODE_BOOST_CUDA_FLOOR_MB=160`、`EXL3_MOE_DECODE_BOOST_LOCAL_FLOOR_MB=256`，init 另加 `EXL3_MOE_DECODE_BOOST_INIT_MARGIN_MB=224 MiB` 覆盖首轮 DFlash2+GDN+QSA CUDA Graph 实耗防触发 WDDM 看门狗）下以 4 席 WDDM 对齐 raw CUDA slabs 复用 `PinnedArena` 与批核在 `~80～190 ms` 内自动激活 `+404～480` 席热专家（`+10～12/L`，重桌面多图下自动温和收缩不越 DXGI `local_budget`）；遇未缓存 `>=1536 tok` 大预填（`EXL3_MOE_DECODE_BOOST_YIELD_TOKENS=1536`）、OOM 或 `lend_vram()` 时 `~120 ms` 保热迁冷自动吐回显存，预填结束 `~80 ms` 零磁盘恢复（并在 Vision `lend_vram()` 后通过 `_sync_decode_boost_state()` 自动核对同步）。`1,496` 次 `PROMOTE_VERIFY=1` 零损坏；4 趟对称 ABBA 实测 STD **`133.79 → 141.94 T/s (+6.09%)`**、BurstEdit **`217.21 → 230.34 T/s`（`-2.44 ms/r`）** |
| `EXL3_MOE_STREAM_MIN_ROWS=96` | **中短增量追问路由阈值**：默认 32 改为 96，让 32～95 tok 多轮短追问避开流式传输直走 CPU-MoE，纯前向提速 +23.7%～+26.9%，端到端 `+72 tok` TTFT 下降 7.9% |
| `EXL3_MOE_RAM_BUDGET_MB` / `EXL3_MOE_COLD_SLOTS` | **ColdPool**：内存不足以容纳全部冷专家时按需从 NVMe 读取。含 Win32 `OVERLAPPED` 多线程读盘、AVX2 repack（-31%）、2-bit LFU 淘汰及两遍扫描同波命中保护 |
| `EXL3_MOE_COLD_KE=1` | ColdPool 淘汰改用近似 Belady 保留分（持久衰减 × 读盘代价），省电档命中率 60.55% → 62.12%，速度 36.21 → 37.30 T/s |
| `EXL3_MOE_FUSED_ROUTE_ISSUE=1` | **单核融合路由发单 + GPU 融合等待回收（v0.3.5 全面升级）**：v0.3.5 将 `routing_std_topk + moe_split_issue + data_ready_flag` 合并为 1×512 线程 16-warp 寄存器级单核（每轮再减 40 次 CUDA kernel launch 与中间全局读写，提前唤醒 CPU 线程），并在 Windows `MEMOPS=0` 下新增单块融合 `done_flag` 等待 + `vec4` 归并 + `consumed_flag` 释放核（再减 40 次 launch，`0 B` 栈溢出）；Ada 架构上 `bsz=2` 切走 `WIDE=1` 128 列 MMA 并新增 `p.runs[1]` 空行掩码零溢出快退（`15/15` 0-ULP，BurstEdit 宽窗达 **`230.15 T/s`**） |
| `EXL3_MOE_MERGE_SORT=1` | 预填时冷热专家合并为单次 `argsort` |
| `EXL3_MOE_PINNED_MAX_MIB` | 锁页内存上限；配合 `run_tabby_managed.py` 动态内存余量检查，系统空闲内存不足时自动下调防卡顿 |
| `EXL3_MOE_RAW_ELASTIC=1` | **弹性显存**：后段热专家按 16 专家整块直调 `cudaMalloc/cudaFree`（0 WDDM 对齐浪费，绕过 PyTorch 池），支持运行中随时向 OS 归还与收回显存 |
| `EXL3_MOE_INT8_PREFILL=1` | INT8 Ragged MoE 预填核（弹性 16K 巨块预填期按 `EXL3_PREFILL_ELASTIC_INT8=1` 自动启用，常规预填默认关闭） |
| `EXL3_EXPERT_STATS_DIR` | 专家热度档案目录（带防覆写 EMA 与 `snapshot-decay` 保护），可按题材分轨；v0.3.0 合入上游 **`#764`** 排除预填块对解码热专家直方图与档案的污染 |

底层内核与运行期 LoRA（v0.3.0～v0.3.2 更新）：
- **运行期 LoRA 全家桶与 Win10 防 TDR 拆弹（合入上游 `#748 / #749 / #750` + 融合 GEMM + `model_init` + v0.3.2 Win10 修复）**：新增 `lora.cu/cuh` 与 `_ExpertLoRABank`，支持在已捕获的 CUDA Graph 内运行期热挂载/切换/卸载 PEFT LoRA（涵盖密集层、GDN 与 MoE 路由专家批量增量），不挂 LoRA 时零额外开销，卸载后与原模型逐比特一致；v0.3.2 在 Windows WDDM 下禁用 `lora.cu` 的非协作式全 SM 自旋 `grid_barrier_sense` 分支，挂 LoRA 且 `m>8 || R>32` 时安全退回两核路径，消除直连 4K 屏下 DWM 抢占 SM 触发 `nvlddmkm 153` 的隐患；TabbyAPI 侧通过 `/v1/lora/*` 端点在线控制。
- **CPU 核与异构线程调度（v0.3.5 Wave-6 重大升级）**：① **AVX-VNNI 单遍 8 行零溢出核（`CHUNK_MAX_M=8`）**：利用 `K=4` 四位平面复用、Port 5 `vpshufb` 卸压与内联 `bcast_busd` 做到 0 YMM 栈溢出，并支持 `K_BLK=16` 单遍 DRAM 读（`m=5..8`），`K=2..8 × m=1..16` 全矩阵 0-ULP；② **Intel 异构 P/E 拓扑自动识别与双缓存行隔离门铃**：默认 `EXL3_MOE_CPU_HYBRID_THRESH=72` 在轻/中波只唤醒 P 核让 E 核保持休眠，重波以 `P:E = 2:1` 加权派发（可用 `EXL3_MOE_CPU_PE_WEIGHT` 覆盖），搭配 `EXL3_MOE_CPU_PRIO=1`（`THREAD_PRIORITY_ABOVE_NORMAL`）防 Windows 后台抢占，40 线程（2×超订阅）30,000 次派发并发竞态压测 `0` 异常；Wave-6 全合集 4 隔离子进程对称 ABBA 实测 Core **`-1.29 ms/r (-6.56%)`**（固定 `W` 加权 `-0.82 ms/r`）、SSE **`-1.17 ms/r (-5.54%)`**、BurstEdit 7/7 窗长全胜、0 B 额外显存；③ 其余保留项：`begin_pass()` 自动钉扎主推理线程至 P 核，`EXL3_MOE_WDDM_FLUSH=1` 主动冲刷 WDDM 批队列（`-0.69 ms/r`），`EXL3_MOE_POOL_UMWAIT=<cycles>` 提供可选 Intel `WAITPKG` 轻睡眠。
- **GPU 核、上游补强与一致性修复（v0.3.2～v0.3.4 更新）**：`GatedResidual` 解码 MMA 化（`EXL3_GR_DECODE_MMA`）；Tensor Core 2D Sylvester Hadamard（`f5dd6322`）；合入上游 **`#732`**（EXL3 GEMM warp-striped `float4` 规约消 SMEM bank conflict）、**`#589`**（`exl3_gemm` 调用方自有锁 + `exl3_gemm_lock_elements`，单测 30 轮双流并发逐位一致）、**`@d02a8bfe`**（`fewq_grid_y` 封顶 256K 固定图网格削减空退 CTA）；清除 `hc_mix.cu` / `hc_fuse.cuh` 对可变激活的 10 处非相干 `__ldg()` 读（`seppia#290`）；`raw_cuda.py` 新增线程级 `cudaSetDevice` 缓存；合入 `77fd6526`、`#777` 与 `BlockSparseMLP` 预填计数修复；**v0.3.4 补齐 Prefill 中途 OOM 异常回收路径**：`BlockSparseMLP.forward` 在异常时以零显存分配回收 `copy_stream` 事件与 `moe_cpu_host` 异步任务，`generator.py` 降档重试前 `unstash` 回滚 `recurrent_state`，杜绝 OOM 重试后异步队列与状态错乱；`tools/audit_ptx.py` PTX 零溢出门禁覆盖全部热核（含 v0.3.4 新增 `moe_promo_batch_xform_kernel`），三架构均保持 `0 B` 栈溢出。

## 3. 长上下文 KV 与预填（QSA，最长 512K）

| 开关 | 作用与实测效果 |
| --- | --- |
| `EXL3_QSA_KV_SYSMEM=1` | 分层 KV：热页驻显存，冷页驻主机锁页内存（PR #661） |
| `EXL3_QSA_LAZY_RAM=1` / `EXL3_QSA_LAZY_SOFT_PAGES` | 锁页 KV 池初始仅 16 页按需几何扩容，启动直省 2.3～2.9 GiB 内存；修复 Windows WDDM 15 GiB 锁页天花板与扩容旧引用滞留 OOM，设软页帽优先刷入二级池 |
| `EXL3_QSA_VEGAS=1` + `EXL3_QSA_FAST_PREP=1` + `EXL3_QSA_VEGAS_STRIDE=4` + `EXL3_QSA_PACKED_FEWQ=1` | 每层独立异步统计并钉扎长文热页，NumPy 矢量化页表准备（38K 单轮省 `-3.76 ms/r`）。**v0.3.5 新增 `NS-04` 跨验证行打包共享打分核（`EXL3_QSA_PACKED_FEWQ=1` 默认开启）**：将多个投机验证行打包进单次 Triton MMA tile 复用 KV 页加载（`R<=4` 用 `R_BLK=4`、`R>=5` 用 `R_BLK=8`），全矩阵 80/80 0-ULP；10 层 QSA 微基准随长度线性提速：**16K `1.03～1.31×`、32K `1.10～2.57×`、64K `1.39～4.19×`、128K `2.22～3.97×`、256K `3.00～5.50×`**（256K `R=16` 从 `1,646.7 µs` 压至 `299.5 µs`） |
| `EXL3_QSA_BULK_STAGE=1` / `EXL3_QSA_BULK_STAGE_MAX_PAGES=2048` | 批量暂存冷 KV 上 GPU（扩展至支持 512K 2048 页），64K QSA 从 42.60 s 压至 3.87 s |
| `EXL3_QSA_PREDEQ=1` | `seq>=5120` 且显存充足时将 QSA KV 预反量化为 FP16，核提速 2.41×，含 256K/512K 64 MiB bitmap 透明子切分 |
| `EXL3_PREFILL_ELASTIC_JUMBO=1` | **弹性借显存 16K 巨块预填**：单次未缓存冷预填 `>=48K`（`EXL3_PREFILL_ELASTIC_MIN_TOKENS=49152`）时，自动借出 2.5G 热专家显存切入 16K 大块 + INT8 预填 + 全量 FP16 QSA 预反量化，结束后自动收回进入满速解码（含断连/异常自动回收、v0.3.0 新增 16K NVML 显存护栏与 `abort_flag` 早退防 Windows `nvlddmkm 153`，以及 `EXL3_MOE_BUFFERED_RECLAIM=1` 7.57× 归还加速）。504K 整篇冷预填约 2.72 分钟（3,086 T/s），真实 HTTP 291K 端到端 85.5 s（3,409 T/s） |
| `EXL3_INT8_PREFILL_MAX_K=8` + `EXL3_PREFILL_SUB_CHUNK=16384` | **`M5-2` 预填解锁（微量化）**：让 30 层 GDN 的 `K=8` 投影走 INT8 Prefill 并与 16K 块对齐免重复切片，GDN 预填耗时 -29.7%，`64K@16K` 提速 +7.0% 至 3,865.5 T/s（16K 净 `ΔKL = +0.00325`，Decode 原精不受影响） |
| `EXL3_RELAY_CACHE=1` + `EXL3_RELAY_BRIDGE_TOKENS=512` | **`M5-3 RelayCaching` 非严格前缀页面拼接**：为每页维护位置绑定哈希与非侵入后缀索引。修改开头 System Prompt 或编辑文档中段（保持页对齐）时跳过 90%～98% 后续页，仅重算改动页与 512 tok 桥接页即接入旧后缀 QSA 页与尾段 GDN checkpoint，原前缀链零污染。64K 改 System Prompt 由 20.74 s 降至 1.13 s（18.4×），同新提示追问 0.37 s（55.7×） |
| `EXL3_PREFILL_BOOST_CHUNK=8192` + `EXL3_PREFILL_8K_MIN_FREE_MB=1350` + `EXL3_PREFILL_6K_MIN_FREE_MB=750` | 独占预填时自动上探 8192/6144 块（OOM 自动回退）。**v0.3.5 校准 Windows WDDM 分块护栏**：修复旧 `750 / 520 MiB` 门槛在 `EXL3_WDDM_PAST_BUDGET=1` 下盲冲 8192 块撞穿 DXGI 本地预算导致隐式换页腰斩预填（曾跌至 `918～1,800 T/s`）的问题——Windows 默认提至 `1350 / 750 MiB` 并对 8192 块增加 `DXGI local_budget` 留白 `>=900 MiB` 校验；配合旗舰档迁至 `split=165 + BOOST-03=16`（启动多留 ~600M 安全垫、解码席位仍达 `105～107 席`），16K/20K/32K/64K 预填全线恢复 **`2,961 / 3,069 / 3,561 / 3,440 T/s`**（单块峰值 `4,613 T/s`，`peak_local` 全程不越预算线） |
| `EXL3_ASYNC_THREAD=1` | **Windows WDDM 混合异步预填分流（v0.3.5 升级，`EXL3_ASYNC_PREFILL_MIN_TOKENS=1024`）**：仅将重预填（`>=1024 tok`）与磁盘缓存 `idle_work()` 卸载到 `exl3-gen` 后台线程，快解码与极短预填直走主 CUDA 线程彻底消除 WDDM 多线程 Graph 提交税（同时保留 `EXL3_ASYNC_THREAD=all` 可选）；同步修复 `AsyncJob.__init__` 取消标记竞态与 `cancel()` 持锁路径遗漏排干问题。对称 ABBA 实测 16K 预填中途取消从 **`14.07 s` 压至 `0.19 ms`**，5ms 事件循环心跳 P50 快 `29×`（`37.85 → 1.29 ms`）、P99 快 `87×`（`5000 → 57.45 ms`），真实 6 阶段压测并发旁路延迟由 `2.36s` 压至 **`0.82s`（2.8×）**，5 连 18K～22K 强杀取消风暴 `0` 死锁、`p95=2.0 ms` |
| `EXL3_RECURRENT_ASYNC_STASH=1` / `EXL3_RECURRENT_PINNED_SLAB_MB=128` | **有界 Windows 安全异步锁页 GDN 快照池（v0.3.2 合入上游 `#551`）**：默认启用 128 MiB 有界锁页 Slab 池以非阻塞 D2H 保存 30L GDN 检查点，并在 Slab 分配时向 `SpillGuard` 同步登记避免误报；256K 槽位 `28.2K` 长文双针 ABBA 4/4 双针命中、`SpillGuard=False (+0.0 MiB)`，常驻服务端多轮复用后消除同步停顿 |
| `EXL3_CPU_CACHE_PAGEABLE=auto` | 二级 KV 缓存改用普通可分页内存，0 MiB WDDM 锁页占用，支持 512 MiB 内存池 + 20 GB NVMe 瞬切 |

另含多项底层 QSA / 预填优化与稳定性修复（含 v0.3.0 / v0.3.4 更新）：
- **`PageTable.defrag()` 保护 QSA 懒扩容与热页池/扩容竞态修复（v0.3.4 新增）**：① 修复 `PageTable.defrag()` 将 660+ 未用空页排到最前导致强行击穿 QSA 懒扩容白吃 `132～135 MiB` 物理显存与 `1.6 GiB` 锁页内存的问题（未用空页隔离至末尾、高位空页原地不动）；② 修复 QSA sysmem 热页池单块写超 `hot_pages` 时自驱逐触发 `KeyError`；③ `qsa.py` `ensure_pooled_capacity` 扩容改为先 `torch.cuda.synchronize` 再释放旧引用，且 `qsa_indexer.py` 扩容后重新读取最新 `layer.qk/qv/sk/sv` 消除扩容时序隐患。
- **`tap-tail` 与 `qsa_half`（v0.3.0 新增，严格无损）**：预填尾部仅截取实际所需特征，峰值分配显存下降 `256～258 MiB`（保留下降 `320～544 MiB`）；QSA 半页路径零位误差提速 `9%～11%`。
- **上游 `#761` 修复（v0.3.0 合入）**：将部分页拷贝对齐到 QSA `compress_ratio`（同时保留本地 `mtp_draft_cache` 支持）。
- **解除 `qsa.py` `bsz>=2` CUDA Graph 假墙**：移除 `prepare_bc_attn_sysmem` 的 `bsz==1` 写死限制，10 层 QSA 并发 `bsz=2` 从 **15.79 ms 降至 2.32 ms（6.8×）**，query 上限放宽至 16。
- **可选 `NVFP4` KV 格式（留库）**：移植上游 PR `#690 f0650f1b` 并完成 QSA sysmem 适配；本机 Ada 上 16K 实测同体积（2.81 GiB/512K）下 `H32 + 4,4` 精度与速度均略优于 `NVFP4`，512K 档默认坚守 `4,4`。

## 4. 内存、显存瘦身与 I/O 保护

| 开关 / 特性 | 作用与实测效果 |
| --- | --- |
| `EXL3_RELEASE_VRAM_COMMIT=1` | **WDDM 显存后备系统 Commit 释放 + 零窗口事前主动护盘（v0.3.2 新增，v0.3.4/v0.3.5/v0.3.5.1 持续加固，`vram_backing.py`）**：绕开 WDDM 1:1 静默提交的私有后备页，经 D3DKMT 零驱逐校验 + `QueryWorkingSetEx` 全页非驻留校验 + 休眠/借还/卸载自动恢复保护，释放 **`~9.8～10.7 GiB`** 进程 Commit。**v0.3.5 / v0.3.5.1 全面加固**：① `pre_prefill` 4 级主动护盘门槛（`<1024→416M / 1024..2047→512M / 2048..3071→640M / >=3072→896M`）+ CUDAGraph 捕获前 512 MiB 护盘 + 预填后按 `128 MiB` 迟滞重释；② **无条件启用 DXGI `local_budget` 留白硬护栏（默认 `EXL3_VRAM_BACKING_MIN_LOCAL_MB=192`，重释要求 `>=320 MiB` 且 `nvml_free>=512 MiB`）与进程级驱逐熔断锁**，彻底根治重桌面多图下 `EXL3_WDDM_PAST_BUDGET=1` 越预算区触发 WDDM 驱逐命中已去提交页导致 `Xid 13 / Illegal Instruction` 的隐患（实机 90.2K 多图漫画 + 74K 弹性预填全程 `0` 报错，在 `140/158 MiB` 两次提前救场）；③ watchdog 轮询提速至 `0.10s` 并补入 D3DKMT 驱逐增量检测；④ 修复 warmup/预填期 Commit 意外长留与 `autosplit` 漏算休眠 `BOOST-03` 槽的问题；⑤ 新增 `pinned_host_alloc_guard` 接入 `row_table / recurrent / qsa` 与 pinned arena 注册，彻底根治 PyTorch `CachingHostAllocator` 2 次幂对齐导致的 `+66 MiB nonlocal_spill` 误报（16K/32K `unexp_delta=0.0～1.0 MiB`） |
| `EXL3_WDDM_RESERVE_VRAM=1` + `EXL3_WDDM_PAST_BUDGET=1` | **DXGI + NVML 三源显存真值、驻留预订与 `SpillGuard` 安全扩容（v0.3.2 新增，`wddm_vram_guard.py`）**：读取硬件真实空闲显存与 WDDM 扣押量，预订驻留底线并由 `SpillGuard` 实时监测非本地共享显存零增量（配合 QSA 与 GDN 锁页增长统计消除误报）。在 4K 直连桌面下将旗舰 `qwen4-dflash` 从 `split=167`（89 席）稳健扩容至 **`split=155`（101 席，+12 席）**，短文常规均速由 `115.19` 升至 **`121.02 T/s`（`+5.1%`）**，全链路零共享内存溢出（`+0.0 MiB`），69K 弹性预填（`3,244 T/s`）与按需视觉识图三关全部通过 |
| `EXL3_WIN_DISABLE_POWER_THROTTLING=1` | **Windows 电源节流豁免（v0.3.2 新增，`run_tabby_managed.py`）**：启动时关闭进程 `ProcessPowerThrottling`（EcoQoS 豁免），防止无窗口托盘子进程被系统降频或挤入 E 核，CPU MoE 带宽从 `39.8` 稳在 **`46.9～47.8 GB/s`** |
| **Windows N-gram 解码异步预取修复（v0.3.0 合入上游 `#776`）** | 修复 Windows 下 N-gram 行表在内联读取后异步预取永久失活的隐蔽 bug。正常 `T=1.0` 暖盘 ABA 实测单轮净省 `-3.09 ms/r`，吞吐直接从 `85.54` 跃升至 **`95.42 T/s`（+11.6%）**，严格逐比特无损 |
| `EXL3_STLOADER_NOBUF=1` | **Win32 多线程 `FILE_FLAG_NO_BUFFERING` 无缓冲直读**：加载多 GB 模型时绕过 Windows Standby 文件页缓存（含 4K 零拷贝快路、4 MiB 对齐中转缓冲与非 4K EOF 安全降级）。全 35B 前向 `logits_max_diff = 0.0`；加载完仍保留 9～10 GiB 干净物理页，不灌爆 Standby、不打碎 2 MiB 连续大页 |
| `EXL3_GR_WEIGHT_QUANT=fp8`（或 `int8`） | **`M7-2` 全 81 处 `GatedResidual` 在线 8-bit 压缩（微量化）**：加载期毫秒级量化 `proj_h / upx_h`，无需改模型文件，立省约 **326 MiB 显存**（多塞 5～7 席 GPU 热专家），全模型净 `ΔKL` 仅 0.006～0.007（小于 A/A 噪声基底） |
| `EXL3_EMBED_CACHE_MB=64` | **流式词表 RAM 行缓存与 PLE 解码零分配（v0.3.3 新增，默认 64 MiB）**：`embed_stream_from_disk=true` 时为 `TableEmbedding` 开启 64 MiB RAM 行缓存（约 30,420 行，实机命中率 `86.9%～87.1%`），并在 `row_table._stage()` 同步后清零 `pin.event`、`ple.py` `seq=1..16` 走零分配解码历史。对称 ABBA 实测 STD **`100.89 → 104.16 T/s`（`+3.24%`, `-0.88 ms/r`）**，BurstEdit **`+4.81%`** |
| `EXL3_NGRAM_CACHE_MB` | **C++ 4-way 组相联 LFU + TinyLFU `NgramRowCache`（上游 `5487ef0e`）**：取代原 Python/NumPy 直接映射表，抗单次长文预填扫描污染并消除 Python 锁开销（Windows 默认 256 MiB） |
| `EXL3_AUTOSPLIT_TRIM` / `EXL3_PREFILL_TRIM_MB` | 加载与预填后自动排干多余 PyTorch 缓存池，旗舰空闲显存由 1.2 GiB 提至 2.1～2.2+ GiB；修复 `proj_h` 75 MiB 零填充与双分配器重复囤积 |
| **上游稳健性修复（v0.3.0 合入 `#780 / #778 / #767`）** | `DiskPageCache` 延迟释放在主线程排干防跨线程竞态；兼容 `PYTORCH_ALLOC_CONF` 并默认启用 `TRITON_DEFAULT_FP_FUSION=1`；修复分词器与停止条件丢弃 EOS token ID 0 的边界 bug |

> **进阶参考：自压保浅压深 `LOD-K3` 模型**（不包含在默认公开模板中）：将 4.22bpw 原精模型的 `L00–L07 / L39 / H8 / V8 / NG8` 保持原精，仅对深层 `L08–L38` 做单桶 `K=3` 二次量化（用 NTFS 硬链接共享其余文件），全模型净 `ΔKL ≈ 0.044`，无需改引擎代码即可在 12GB 卡塞入 112 席 GPU 热专家（`split=144`）、常驻内存压至 ~8.2～10 GiB。

## 5. TabbyAPI 部分（`patches/tabbyAPI.patch`）

基线已于 `v0.3.0` 升级至上游 `9c601088`（自带 `#540 cache_salt` 多租户前缀隔离、`#541 shared_chunk_size / prefill_cooldown`、`#543` traceback 脱敏、`#544 adjust_cache_size` 回归修复、`#545` 工具参数单元素数组、`#520` 原生 Xet 下载），补丁共 16 个本地改动文件（v0.3.5 新增 `F3` 系统提示词页对齐与跨修改精确回放，v0.3.5.1 新增不可恢复 CUDA Context 错误自动退出防 `503` 占坑，v0.3.5.2 新增单次请求多图批量共享装卸与同进程稳定多模态 ID 复用）：

| 功能 | 说明 |
| --- | --- |
| **`F3` System Prompt 256-tok 页边界对齐 + 跨系统修改精确回放（v0.3.5 新增，`system_page_align.py` / `turn_token_cache.py`）** | 当 `EXL3_RELAY_CACHE=1` 时自动启用 `EXL3_SYSTEM_PAGE_ALIGN=256`（可手动覆盖或设 `0` 关闭，默认 `EXL3_SYSTEM_PAGE_ALIGN_MIN_TOKENS=256`、`EXL3_SYSTEM_PAGE_ALIGN_MODE=html_comment`，1..4 极小余数自动切紧凑空白防多撑页；4K 首字概率实测偏移仅 `0.00033`、top1 100% 一致；带 LRU 缓存且不原地修改原始消息）；同步为 `ExactTokenTurnCache` 新增 `(sys_prefix_tokens, post_sys_hash, assistant_sig)` 次级索引（向后兼容磁盘持久化），让多轮 Agent 在动态修改 System Prompt（时间、打开文件树、工具列表）后仍能 100% 逐 token 还原历史隐藏 `<think>` 并触发 RelayCaching 零拷贝拼接。真实 20K 多轮 Agent 对称 ABBA 实测 Turn-2 预填 **`21.73s → 2.16s（10.04× 提速，零拷贝跳过 69 页 / 17,664 tok）`** |
| **运行期 LoRA 端点（v0.3.0 合入 PR `#526`）** | 打通 ExLlamaV3 的 `POST /v1/lora/load`、`GET /v1/lora`、`POST /v1/lora/unload` 与 `config.yml` 中的 `lora` 段；每次变更自动重建 generator 防止旧权重 KV/GDN 前缀串味，并在 Tensor Parallelism 与 `disk_cache_dir` 启用时安全拒绝 |
| `POST /v1/model/vram/lend`、`/reclaim`、`GET /status` | 运行中临时向系统归还显存（0.93 s 还约 4 GiB，收回加速至 2.26 s，前缀缓存无损），含 `elastic_prefill` 实时状态与统计计数；**v0.3.4 在 `lend_vram()` 后调用 `_sync_decode_boost_state()`**，防止外部借显存后 `BOOST-03` 状态失同步 |
| 识图自动微弹性 & 单请求批量共享装卸（v0.3.5.2 升级） | 剩余显存低于 `EXL3_VISION_ELASTIC_MIN_FREE_MB` 时识图前自动借出 `EXL3_VISION_ELASTIC_LEND_MB`，识完即还；**v0.3.5.2 新增 `get_image_embeddings_batch_exl3()` 与 `MultimodalEmbeddingWrapper.add_many()`**，多图请求在 `load_lock` 外先完成取图解码，再仅加 1 次锁、至多微借 1 次显存、只装卸 1 次视觉塔连续编完本轮全部未缓存新图（10 页 `1024×1536` 高分图总耗时由 `~33s+` 压至 `9.85s`，12 页多轮总耗时 `10.12s`） |
| `EXL3_VISION_LAZY_LOAD=1` / `EXL3_VISION_LAZY_UNLOAD=1` & 稳定多模态 ID 复用（v0.3.5.2 升级） | 视觉塔真按需 0 MiB 懒加载，用完立即卸载，开机省约 1 GiB 内存；**v0.3.4 懒加载视觉塔传入 `drop_tensor_cache=False`** 杜绝草稿图 UAF；**v0.3.5.2 新增同进程内容指纹稳定索引注册表（配合 ExLlamaV3 `MMEmbedding.reassign_index()`）与 `tabby_config.example.yml` 默认 `sysmem_multimodal_cache: 1024` / `sysmem_recurrent_cache: 1024`**（模型卸载自动清空，变内容绝不误撞），彻底根治长多图会话超限重编码换新 ID 叠加热点检查点挤出导致的前缀缓存坍塌（实测 36 页多轮命中率 `98.0%`，强压 `2 MiB` 溢出重编仍保持 `6/6` 页哈希 `100.0%` 一致），并借 `url_aliases` 解除 `turn_token_cache` 对原地改写 `message.content` 的隐式依赖 |
| 多轮前缀缓存 & 状态页 & `winloop` 断连防护 & 致命 CUDA 防占坑 | 保留 PR `#537`（按 token 精确复用多轮 KV 与 GDN 状态，补齐请求桩缺失属性防护）与 `#538`（真实预填计时与曲线平滑）；**v0.3.4 在 `endpoints/server.py` 新增 `_WinloopDisconnectGuard`**，抑制 Windows `winloop` 客户端主动取消 SSE 流时刷出约 700 行 `Cannot call write() when UVStream is closing` 异常栈；**v0.3.5.1 在 `backends/exllamav3/model.py` 新增致命 CUDA Context 错误识别（`EXL3_EXIT_ON_FATAL_CUDA=1` 默认开启）**，遇不可恢复的 `illegal instruction / illegal memory access / device-side assert / launch failure` 时延迟 0.35s 退出进程交由 `llama-swap` 立刻回收显存并干净重启（可恢复 OOM 不受影响） |

## 6. 启动与管理脚本

| 文件 | 作用 |
| --- | --- |
| `LocalLLM_Tray.ps1` + `本地LLM开关.vbs` | 系统托盘程序：托管 llama-swap（v0.3.5.1 默认追加 `-watch-config` 修改 yaml 自动热重载），平时 0 显存，按需加载、10 分钟闲置卸载；右键切换档位、卸载、暂停自动加载、一键直达活跃 TabbyAPI 状态监控页（`/ui/status.html`）、开机自启。v0.3.0 移除了 WinForms 定时器中 4 处 `.GetNewClosure()` 改为 `Tag` / `-Context` 传参，根治后台轮询偶发 `$script:State` 丢失导致 `property 'BusyAction' cannot be found` .NET 崩溃弹窗的问题 |
| `llama-swap.example.yaml` | 7 个基于公开 4.22bpw 主模型的完整档位：`qwen4-256k`、`qwen4-dflash`、`qwen4-dflash-512k`、`qwen4-dflash-lite`、`qwen4-lite`、`qwen4-eco`、`qwen4-mini` |
| `run_tabby_managed.py` | 启动前豁免 Windows 电源节流（EcoQoS）、按实时可用内存自动护航锁页上限；空闲后按 `warm_start_prompts.json` 静音预热前缀缓存 |
| `stop_tabby_graceful.py` | 停机前先调用卸载接口，确保专家热度档案安全落盘 |
| `build_exllamav3.ps1` | Windows 本地编译脚本（含过长路径检测提示） |

---

## 尝试过但没有采用的方案（避坑清单）

这些方向在本机实测无净收益或存在明显副作用，记录在此以免重复踩坑：

- **12GB 旗舰档开启双阶段 `DMTP`（MTP + DFlash2-HC）**：虽然 `E[L]` 在 50K 长文上可高出 `+24%～+43%`、全题材高 `+9.1%`，但现役 `DFlash2-CN-V2 + DSpark` 短文单轮分母已压至 `~21～23 ms/r`，DMTP 每轮额外多出的 MTP 投影 + 双阶段同步税（`+4.5 ms/r`）令短文净吞吐倒退约 `-8.6%`（且 50K 预填多花 `2～4 s`）。引擎纯 Python 支持已留库待大显存或慢目标场景复用，12GB 主力档不默认启用
- **直接替换社区 DFlash2 权重、零训练静态 TIES 合并、异坐标系码本拼接或 Forward-KL 重训**：正常 `T=1.0` 独立子进程夹心 ABBA 实测显示，自蒸馏原装 `DFlash2-CN-V2` 在日常中文与 50K 中文分析（`E[L]=3.29`, `102.2 T/s`）上连续守擂胜过社区权重及多种零训练/重训变体——异源主干合并破坏中文长程协同，直接拼入异坐标系码本行因 `hidden_projection` 余弦仅 `+0.026` 导致工具调用与长文退化，5 层小草稿用高温度 Forward-KL（`tau=0.95`）重训会产生 Mode-Covering 摊平效应
- **Decode 期 GPU+DMA 并发帮 CPU 扛冷专家 & PCIe x16 下盲目加宽换槽预算**：双通道 DDR4 共享内存控制器争抢拖慢 CPU 剩余专家 `+18%～+86%`；即便升至 `PCIe 4.0 x16`，高频热轮换槽仍会撞上 DDR4 内存控制器带宽墙
- **`F1` 联合块最优传输验证（Block Verification）**：算法本身严格无损（误差 `1.22e-15`），但在 `top_k=20 + temp_scale=0.8 + DSpark` 下 `r=0` 硬淘汰占比达 `54.9%～68.8%`，14 组实测增幅仅 `-0.05%～+0.16%`
- **`F4` DFlash2 零重训 2-Step 条件精修**：把部分已解词喂回草稿触发 OOD 分布偏移，中文小说 `pos1` 接受率反从 `28.1%` 跌至 `23.5%` 且每轮多耗 `+3.0 ms`
- **`F5` Qwen4 256 专家跨矩阵共享子空间分解（MoE-SVD / D²-MoE）**：实测 256 路由专家均值基座能量精确仅 `0.39%`（`=1/256`），两两矩阵余弦 `0.0008` 贴平白噪声，共享知识已被架构抽离至 `shared_expert`，无跨专家低秩冗余
- **`F8` TurboQuant 3-bit KV 与 `rk4v4 / rk3v3` 旋转高斯 Lloyd-Max KV**：16K 真实缓存回读实测中，`TurboQuant_3_3`（`KL=0.0254`）与 `rk4v4 / rk3v3`（V 未旋转 + K 组宽偏大）精度与速度均输给原生带 H32 旋转的 `4,4`（`KL=0.0062`）与 `3,3`（`KL=0.0101`）；同样无旋转 `NVFP4` 在 Ada 上也小输于 `4,4`
- **原版 `Regret-Gated`（`top1-top2 <= G`）有损宽松验证**：未约束草稿词自身遗憾，在 `T=0` 代码放行 `8.12 nats` 错词致语法错、在 `T=0.7` 中文把目标自评 PPL 从 `1.554` 打崩至 `2.731`
- **`ECHO` 2 枝浅树投机验证**：在 `M6-1` 最大耦合 + `DSpark` 双边夹逼下，双枝验证开销吃掉全部 `E[L]` 收益，纯净 ABBA 吞吐落后热态基线
- **`lm_head` 无损 MIPS 剪枝 / 深层孪生冷专家替代 / DFlash2 单会话在线 LoRA TTT**：2048D 球面残差过大仅跳过 0.08%；256 专家高度正交合并反涨 +6.96% PPL；在线 TTT 20 步即过拟合且多占 2.28 GiB 显存
- **`NS-09`（等 CPU 空泡发预取核预热 48 MiB L2）与 `seppia#281`（Ada L2 持久钉扎 30L GDN 状态池）**：对称 ABBA 实证 `moe_dense_prefetch_kernel (12 MiB)` 反而挤占共享 L2 且叠 40 次内核开销，令常规 4 题净亏 `-1.68%`（`+0.34 ms/r`）、代码编辑净慢 `+2.39 ms/r`；Ada 48 MiB L2 持久钉扎在 120 MiB MoE 流量冲刷下 `q=8` 仅省 `31.4 µs`（占整轮 `0.15%`），`q=16` 设 `30–32 MiB` 持久区反亏 **`+162～+262 µs (-10%～-14%)`**，均已彻底清理不合入
- **`NS-11`（强降 `cudaLimitStackSize` 回收驱动栈显存）**：本机全周期实测驱动栈稳在 `1024 B` 无静默泄漏，强降 `512 B` 反触发 `c10_cuda` 异常
- **双阶段位平面主头剪枝（`S1`）与反转 `LOD-K3` 压深主力**：现役 EXL3 `K=8 lm_head` 仅占 `1.11～1.15 ms/r`，4-bit Cauchy-Schwarz 严格无损幸存率高达 `99.94%`，收益极微；全专家压 `K=3` 最低净 `ΔKL` 仍有 `0.027～0.058`，旗舰档维持 100% 原精 `4.22bpw`
- **四条实测红线（避免误配掉速/崩溃）**：① Win10 WDDM 下 `EXL3_MOE_SHARED_STREAM=1` 必亏 `+1.01 ms/r`；② `BurstEdit` 宽窗硬上限 `M=16 (draft=15)`，`M=24/32` 会跌出快核暴跌；③ `split=155` 下 `EXL3_PREFILL_ELASTIC_LEND_MB` 保持 `2560`（拉至 `3200` 强开 16K 巨块会在 69K 尾部触发 `Xid 13`）；④ Windows 本地编译必须携带 `EXL3_MOE_CLANG_CL=clang-cl.exe`（漏传会退回 MSVC `cl.exe` 令 `avx2_sk` 从 `41.5` 暴跌至 `6.0 GB/s`）
- **v0.3.5 实测证伪并清理/撤回的 7 项尝试**：① **Windows WDDM 下 `EXL3_ASYNC_THREAD=all` 将解码 `iterate()` 放入非 CUDA 初始化线程**：同进程锁定 ABA 拆解证实存在 `+2.4～+3.5 ms/r` 固有 WDDM 多线程 Graph 提交税，改为默认混合 prefill 分流模式后彻底消除；② **提升 `exl3-gen` 工作线程至 `THREAD_PRIORITY_ABOVE_NORMAL (1)`**：与同绑在 6 颗 P 核 SMT 且同为 `PRIO=1` 的 CPU MoE 池争核，拖垮 Core `-28%` / 16K `-44%`，立即移除恢复 `PRIO=0`；③ **压低 `EXL3_MOE_CPU_HYBRID_THRESH` 至 `40/42`**：提前唤醒 E 核拖慢主流 `R=3..5` 同步（`+1.4～2.6 ms`），维持默认 `72`；④ **关闭 `EXL3_MOE_WDDM_FLUSH=0`**：端到端 Core4 反慢 `+0.71 ms/r`，保留默认 `1`；⑤ **`sm_89` 强加 `tile_min_blocks=3` 压寄存器**：反慢 `+5%～+7%`，撤回；⑥ **路由 `shared_experts` 强切 `sh_coop`**：L0 实测全为 `K=8`（`2048×512`），图捕获 `BC_GatedMLP` 已贴近带宽上限；⑦ **`split=155` 下跳过 DXGI 留白校验盲冲 8192 预填块**：在 4K 桌面稍紧时 `peak_local` 超预算 `+537 MiB` 令 32K 预填暴跌至 `918～1,800 T/s`，已通过 `1350 / 750 MiB` + `DXGI >=900 MiB` 护栏与推荐 `split=165 + BOOST-03=16` 根治
- **v0.3.4 实测证伪并清理/否决的 4 项尝试**：① **将 `EXL3_MOE_DECODE_BOOST_YIELD_TOKENS` 从默认 `1536` 静态提高到 `4096`**：四臂对称 ABBA（`A1(1536)→B1(4096)→B2(4096)→A2(1536)`，`srv_err=0`、`oom=0`、`expert_stats` 只读隔离）实测 `4096` 仅在浅上下文 `2.1K～2.4K` 快 `250～320 ms`，但增量达 `3K+` 或 95K+ 深上下文时因 `BOOST-03` 占住 `455～517 MiB` 显存使瞬时空闲压至 `164～176 MiB` 触发 WDDM 隐式换页（`3.65K` 反慢 `+190 ms`，99K 深上下文 `3.44K` 反慢 `+320 ms`，桌面显存稍紧时慢 `3.8×` 达 `6.64 s`），故维持默认 `1536`；② `F6` 浅层 `L0～L3` 题材指纹自动切档（衰减旧历史误伤跨题材通用基干专家，冷切首 128 tok 反慢 `+4.25 ms/r`）；③ `F2` 轮间空闲批补换（在 `BOOST-13` + `adaptive max_b=8` 基线上 4 趟 ABBA 首 128 tok `19.49→19.84 ms/r` 统计偏弱，强补弱计数长尾反挤出通用基干专家）；④ `DFlash2-CN-V3` 二轮加噪校准对照 `v3_e2etv_r2_calib`（离线 `3.1717` 弱于 `r1` 的 `3.1869`，不晋升）
- **v0.3.3 实测证伪的 4 项尝试（均已彻底清理）**：① `TableEmbedding` 2048 行 `+8 MiB` GPU FP16 LRU 环（4 趟对称 ABBA 同 `E[L]` 口径下无端到端净提速，不值得占 8 MiB VRAM）；② `PLE` 空窗 `warm_anchor_to_cache` 提前预取（实测 `ple_rt_lookup` 未降反增 `+294.6 µs/r` 随机 SSD 读取并引发 32 次 prefetch miss）；③ 将 `EXL3_NGRAM_CACHE_MB` 从 256 扩至 1024 MiB（19.8 GB 3-gram 表命中率仅从 `40.0%` 升至 `42.5%`）；④ 调高 `hc_mix.cu` `gr_decode_mma_min_r`（81 站点独立微基准证实 Ada `sm_89` 上 `R>=2` 原生 MMA 全线优于 scalar）
- **CPU 次热专家预解包成 INT8/INT16 存内存 / `EXL3_MOE_SHARED_STREAM=1` / SwiftSpec 多流并发 / `top_k` 16→32 / 同挂 MTP+DFlash2 / `sparse_draft_head`**：在本机 12GB WDDM 环境下同步税、带宽墙或显存代价均大于收益
