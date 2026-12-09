# LocalLLM

在 12GB 显卡 + 32GB 内存的 Windows 电脑上本地运行 Qwen4-35B-A3B（MoE）的一套改造：

- 给 [ExLlamaV3](https://github.com/turboderp-org/exllamav3) 和 [TabbyAPI](https://github.com/theroyallab/tabbyAPI) 打的补丁，主要针对 CPU/GPU 混合 MoE、投机解码、256K 长上下文和 Windows WDDM 的显存/内存限制
- 一个托盘程序和 [llama-swap](https://github.com/mostlygeek/llama-swap) 配置：平时不占显存，收到请求自动加载，闲置自动卸载

> Unofficial patches for ExLlamaV3 and TabbyAPI, tuned for running large MoE models on a single 12 GB GPU under Windows. Not affiliated with the upstream projects — please do not report issues from this patch set upstream.

改了什么、每个开关的作用和实测数字，见 **[FEATURES.md](FEATURES.md)**。

作者机器上的大致速度（RTX 4070 Ti 12GB、i5-12400F、32GB DDR4）：

| 档位 | 显存 / 内存 | 解码速度 |
| --- | --- | --- |
| 旗舰（DFlash2 草稿） | 12GB 显卡，余约 2.1G | T=0 约 107 T/s，T=0.7 约 93 T/s |
| 游戏共存 | 约 6.8G 显存 | 约 33～40 T/s |
| 最省 | 约 5.9G 显存 / 约 6G 内存 | 约 21 T/s |

64K 上下文冷启动预填约 3,380 T/s。

---

## 目录

```
patches/exllamav3.patch     ExLlamaV3 补丁
patches/tabbyAPI.patch      TabbyAPI 补丁
setup.ps1                   拉取上游源码、打补丁、生成配置
build_exllamav3.ps1         编译 ExLlamaV3
llama-swap.example.yaml     llama-swap 配置模板（6 个档位）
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
| ExLlamaV3 | [`e900f844`](https://github.com/turboderp-org/exllamav3/commit/e900f844f13616e818d686e6703232f64e9fdde9)（dev 分支，v1.7.1 之后） |
| TabbyAPI | [`5a9afb1`](https://github.com/theroyallab/tabbyAPI/commit/5a9afb1620734c22aeb46af86cdd6642ea7fa970)（main 分支） |

补丁要打在这两个提交上。上游更新后不保证还能直接打上去。

## 安装

需要：Windows 10/11、NVIDIA 显卡、Python 3.12、Git、CUDA Toolkit 13.0、Visual Studio 2022（C++ 桌面开发）、LLVM（`scoop install llvm`，提供 clang-cl）、[llama-swap](https://github.com/mostlygeek/llama-swap)（`scoop install llama-swap`，或者把 `llama-swap.exe` 放到本目录）。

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
.\.venv\Scripts\python -m pip install -e src\tabbyAPI

# 3. 编译打过补丁的 ExLlamaV3（默认编 RTX 40 系；30 系先设 $env:TORCH_CUDA_ARCH_LIST="8.6"）
.\build_exllamav3.ps1
```

注意第 2 步装 TabbyAPI 时**不要**带 `[cu13]` 之类的 extra，否则会装上官方的 ExLlamaV3 wheel，覆盖掉补丁版本。

## 模型

本仓库不包含模型。作者测试用的是：

- 主模型：`Qwen4-35B-N20B-A3B-Uncensored-EXL3-SC-4.22bpw-H8-V8-NG8`
- 草稿模型：`Qwen4-35B-A3B-Dflash2-CN-V2-EXL3-5.0bpw`

放到 `models\` 下。用别的模型时，改 `llama-swap.yaml` 里的 `useModelName`、`--draft-model-name` 和 `src\tabbyAPI\config.yml` 里的 `model_name`。

## 使用

双击 `本地LLM开关.vbs`，右下角出现托盘图标。

- OpenAI 兼容接口：`http://127.0.0.1:5000/v1`，模型名填 `qwen4-dflash`、`qwen4-256k` 等（见 `llama-swap.yaml`）
- 第一次请求会自动加载模型（二三十秒），10 分钟没有请求自动卸载
- 右键菜单可以手动切换档位、卸载、暂停自动加载、设置开机启动

**`llama-swap.yaml` 里的参数是按作者机器调的**（`--cpu-moe-split-experts`、`EXL3_MOE_PINNED_MAX_MIB`、QSA 页数等）。显存或内存不同的话，先从“游戏共存”或“最省”档开始，再慢慢放宽。

## 致谢

补丁里除了作者自己的改动，还合入了以下尚未进入上游的 PR，感谢原作者：

- ExLlamaV3：#641（Jean-David Rioux）、#660 / #661 / #672 / #674 / #684（Komeiji-Shiki）、#690（Heitor Felipe Soares Silva），以及 #490、#622、#623、#667、#712
- TabbyAPI：#537（Komeiji-Shiki）、#538

## 许可证

- 脚本、文档和 `patches/exllamav3.patch`：MIT（ExLlamaV3 本身为 MIT）
- `patches/tabbyAPI.patch`：AGPL-3.0（与 TabbyAPI 相同）

详见 [LICENSE](LICENSE)。
