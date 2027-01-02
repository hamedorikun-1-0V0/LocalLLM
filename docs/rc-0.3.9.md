# LocalLLM v0.3.9 候选版试用指南

这份候选包给 Unbound 4.22、KFC v2 3.50 和 KFC v2 4.50 提供同一套 Windows 引擎、TabbyAPI 和托盘。使用原模型 ID 会沿用原来的档位。两个新 ID 适合对照测试长代码任务。

## 选择档位

| 模型 | 日常使用 | 长代码 | 默认切分和动态槽 |
| --- | --- | --- | --- |
| KFC v2 3.50 | `qwen4-dflash-kfc` | `qwen4-dflash-kfc-code` | 156，48 槽 |
| KFC v2 4.50 | `qwen4-dflash-kfc-450` | `qwen4-dflash-kfc-450-code` | 180，8 槽 |
| KFC v2 3.50 + LoRA | `qwen4-dflash-kfc-lora` | 使用原 LoRA 档 | 156，48 槽，关闭磁盘 KV 缓存 |
| Unbound 4.22 | `qwen4-dflash` 等原档位 | 保留已有选择 | 按原模板 |

代码档在托盘里带有“代码档”字样，也可在客户端直接填写表中 ID。两个短别名分别是 `qwen4-kfc-code` 和 `qwen4-kfc-450-code`。只选择其中一个即可。切回日常档时仍使用原来的热度目录。

### 两个代码档做了什么

- 启动器在导入引擎前处理 `--localllm-kfc-code`。它把会话统计存到相应热度目录下的 `kfc-code` 子目录。首次使用从空档案开始。档案会影响后续加载时的专家分布。
- 验证批次从 4 行开始使用混合位宽 CUDA 内核。生成期间只和锁页内存里位宽相同的专家对换。BOOST 最多使用 4 槽，更低的个人上限继续生效。融合预填默认关闭。启用对换时可能有短暂停顿，生成内容也可能变化。
- 原有 10 个模板的模型名、别名和参数保持不变。未指定 `EXL3_EXPERT_STATS_MODE` 时，默认按指数移动平均（EMA）保存热度，权重沿用 `EXL3_EXPERT_STATS_EMA_ALPHA`，默认 0.15。显式设置 `session` 才按整场会话统计。
- 会话统计针对缺失时即时调入专家的模式。启用锁页内存并分配备用槽后，`EXL3_MOE_CPU_PROMOTE` 才生效。`qwen4-lite` 和 `qwen4-eco` 使用周期调度，保留原来的统计方法。没有固定对换控制器时，状态接口可省略相关字段，监控计数仍为零。
- 公共修复涵盖磁盘 KV 缓存慢写入、DFlash2 图捕获和延迟加载提交。新的状态指标可用于观察前台页等待、短 n-gram 查询等待和固定专家对换时间。
- 普通档沿用原来的磁盘 KV 缓存格式和标识计算方法。旧版 Wheel 和候选 Wheel 的模块版本字段不同，这个字段会参与缓存标识计算。升级后首次请求需要重新预热。代码档还会把影响数值的选项计入标识，与日常档隔离。

如需单独测试某一项，可在日常档的副本中调整 `env`，用新的模型 ID、别名和热度目录。代码档通过 YAML 锚点继承同位宽日常档的环境与停止命令，`cmd` 各自独立。调整切分或草稿参数时请同时检查两个命令。

| 可选变量 | 默认值 | 用法 |
| --- | --- | --- |
| `EXL3_EXPERT_STATS_MODE` | `ema` | 指定 `session` 后按步数合并档案 |
| `EXL3_MOE_FIXED_SWAP` | `off` | `idle` 在空闲时对换，`live` 在生成中对换，`both` 启用两者 |
| `EXL3_MOE_MIXED_GEMV_MIN_ROWS` | 0 | 设为 4 可试用多行验证 |
| `EXL3_MOE_MIXED_PREFILL_ROWS` | 0 | 设为 128 可试用短提示词的分组预填 |
| `EXL3_MOE_GPU_EXPERT_MIB` | 0 | 指定每层 GPU 专家载荷预算。需要正数的 CPU 切分，其他显存开销另计 |
| `EXL3_MOE_DECODE_BOOST_EXTRA_MB` | 0 | 长时间运行后出现换页降速时，可尝试增加 256 MiB 余量 |

切换这些选项需要重新加载模型。先用短请求观察首字耗时，再比较较长的输出。建议按聊天、代码、再聊天的顺序测试，并记录每段速度与最大停顿。试验分支在一台 4070 Ti 12 GB 上的固定文本回放中，代码段提速，首次聊天反而下降。不同任务、显卡、热度和后台负载都会影响结果。

## 安装、升级和回退

1. 保留原安装目录。在单独的短路径解压候选包，建议目录名不带空格。按 [README](../README.md#安装) 安装。初次运行 `setup.ps1` 会核验 `dist` 中两个 Git bundle 和一个 Wheel，再还原两份源码。Git bundle 只包含各自候选分支可追溯的历史。版本清单不引用未创建的正式标签。
2. 准备 Python 3.12、PyTorch 2.11.0+cu130、其余 Python 依赖、llama-swap 和所需模型。首次安装可运行 `.\setup.ps1 -ModelsPath D:\LocalLLM\models` 复用 v0.3.8.4 的模型、DFlash2 CN V3 与 65K 提案头。新生成的 `src\tabbyAPI\config.yml` 和 `llama-swap.yaml` 会一起更新模型、草稿和提案头路径。缓存、日志和热度仍在新目录中。
3. 使用 `llama-swap.exe -config llama-swap.yaml -validate` 检查配置，完整新模板应报告 12 个模型。安装器会跳过已有 YAML。沿用旧配置时，可对照模板补上两个锚点及代码档并重启托盘。缺少对应模型 ID 时，托盘会隐藏该选项。
4. 试用前先退出旧托盘并让旧后端释放显存。两个版本使用同一个托盘互斥锁和本机代理端口。需要回退时退出候选版，再从原目录启动。旧版引擎、接口与配置保留为一套，避免跨版本混用。

候选包不包含模型、个人档案、密钥、驱动、llama-swap 或 Python 依赖。使用源码分支且没有本地 bundle 时，默认安装会从官方仓库取得补丁基底并重放补丁。维护者可以查看[分支与构建流程](maintenance.md)。

## 复核一份模型配置

装好上述依赖后，验收工具还需要 `httpx`。它从清单核对 Wheel，在临时目录加载引擎、接口和本地模型。测试在进程内完成，使用独立鉴权，不启动公网或本机监听服务。每次执行使用新的输出目录。

```powershell
$wheel = (Get-ChildItem -LiteralPath .\dist -Filter *.whl).FullName
.\.venv\Scripts\python -B tools/smoke_profile.py --wheel $wheel --models .\models --profile qwen4-dflash-kfc-450-code --out tmp\test-450
```

验收使用仓库模板。为隔离当前环境，关闭后台预热请求，将磁盘缓存预算限制为 1 GiB，开启指标和鉴权，并把热度最小保存间隔设为 1 步。首轮结果在输出目录下的 `report.json`，其中包括实际模型、上下文配置、引擎与扩展摘要、生成长度、命中数量、对换次数和最长对换时间。重载检查可以用 `--seed` 指向上一轮对应的单份热度 JSON。加载长上下文配置只表明成功分配并执行了测试请求，不能据此推断全窗口填满时的性能。
