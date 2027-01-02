# LocalLLM 源码维护手册

LocalLLM 管理配置模板、启动器、版本清单和安装工具。ExLlamaV3 与 TabbyAPI 各自保留官方 Git 历史。修改引擎时在引擎仓库提交，修改接口时在接口仓库提交。主项目的一份 [versions.json](../versions.json) 将两个完整提交号和发布文件绑定在一起。

## 从哪里看改动

| 仓库 | 官方开发线 | 已发布源码 | v0.3.9.1 热修范围 |
|---|---|---|---|
| ExLlamaV3 | [dev](https://github.com/turboderp-org/exllamav3/tree/dev) | [localllm](https://github.com/hamedorikun-1-0V0/exllamav3/tree/localllm) | [v0.3.9...v0.3.9.1](https://github.com/hamedorikun-1-0V0/exllamav3/compare/localllm-v0.3.9...localllm-v0.3.9.1) |
| TabbyAPI | [main](https://github.com/theroyallab/tabbyAPI/tree/main) | [localllm](https://github.com/hamedorikun-1-0V0/tabbyAPI/tree/localllm) | [沿用 v0.3.9 的同一提交](https://github.com/hamedorikun-1-0V0/tabbyAPI/tree/localllm-v0.3.9.1) |

主仓版本用 `v0.3.9.1`，两个 Fork 的对应标签用 `localllm-v0.3.9.1`。独立实验从 `localllm` 开分支，测试通过后才考虑合并。向本项目贡献改动时，请把 PR 的目标设为相应 Fork 的 `localllm`。

[早期源码索引](source-history.json) 记录 v0.1.0 到 v0.3.8.4 的 16 个公开版本。重建时逐个读取主仓原标签的 setup.ps1 与二进制补丁，按当时的官方基底重放，保留原标签指向的内容和历史顺序。两份有效源码相同的相邻版本可以共用一个提交，每个版本仍有标签。历史索引中的提交粒度为已发布版本。新的功能分支保留逐项提交。

## 安装和核验

正式版默认从公开 Fork 检出并核验 `localllm-v<版本>` 标签。发版前构建的离线候选包带有 `dist` 目录，默认安装优先核对本地两个 Git bundle 和 Wheel，再从 bundle 检出锁定的提交；没有 bundle 的候选版源码包默认使用补丁重建。下文的 `--history` 和 `--remote` 用于具有对应标签和远端引用的维护仓库，未推送的候选版应使用本地核验。

从项目根目录运行 PowerShell。普通安装使用 Git 和 PowerShell 5.1 或以上版本。维护命令使用 Python 3.12 和支持 `git merge-tree --write-tree` 的 Git。以下命令均按默认的 `src` 路径演示。维护者使用独立工作树时可传 `--sources`，指定同时包含 `exllamav3`、`tabbyAPI` 两个子目录的路径。

```powershell
.\setup.ps1
.\setup.ps1 -CheckOnly
python tools/release.py verify --remote --history
```

新安装先克隆到同级临时目录，再核对完整提交、Git 文件树和已有标签，成功后才移动到目标位置。Fork 模式将官方仓库命名为 `origin`，本项目的 Fork 命名为 `fork`。有旧目录时脚本直接保留，`-CheckOnly` 单独检查已跟踪文件、索引和补丁摘要。它不会替你更新旧安装，也不会覆盖现有配置。

需要从官方基底重建时，在另一个空目录安装项目并运行 `.\setup.ps1 -Source Patch`，随后运行 `.\setup.ps1 -CheckOnly`。这种模式保留官方 HEAD，补丁内容放在 Git 索引和工作区。历史审计、开发和发版使用 Fork 模式的完整仓库。

`verify` 能在临时索引中重放清单里的补丁，不需要切换当前分支。`--remote` 对照 GitHub 的分支或标签，`--history` 重放早期源码索引，`--wheel <文件路径>` 核对归档、RECORD、源码和正式发布文件摘要。历史 v0.3.8.4 的官方 Wheel 在版本文件中含发行后缀，且缺一份 FLA 许可证。仅对该文件的精确 SHA-256 允许这两处已知差异。新构建会额外收录源树中的许可证。

## 日常开发

每项优化开一个短期分支，使用工作树即可让现用目录和实验目录并存。例如只改引擎时可以运行以下命令。

```powershell
git -C src/exllamav3 fetch fork
git -C src/exllamav3 worktree add -b feature/cache-latency ..\..\tmp\cache-latency fork/localllm
git -C tmp/cache-latency status --short
```

提交前检查署名、暂存区和差异。请勿提交密钥、个人热度档案、运行日志、模型或编译产物。面向公开仓库时可使用 GitHub 提供的 noreply 邮箱。测试完成后，明确选择要推送的分支，例如 `git -C tmp/cache-latency push -u fork feature/cache-latency`。私有草稿和历史试验保持在本地。

## 跟进官方

每次准备发版或需要上游修复时主动运行一次，使用新的报告文件名。

```powershell
python tools/upstream.py --fetch --out tmp/upstream-review.json
```

该命令只更新官方远程跟踪引用。报告包含共同祖先、双方提交、每条上游提交涉及的文件、涉及 RTC 的提交、两边最终内容已经相同的路径和三方试合并的冲突路径。它不会在工作树里启动合并。报告中的分类只能帮助定位需要审查的范围，文件没有冲突也需要验证接口与运行结果。

少量独立修复可以在 `sync/...` 工作树逐项 `git cherry-pick -x`，保留上游来源。整批更新先在同步分支合并并验证，不要在正在提供服务的目录直接操作。完整合入官方某个基底后，在准备候选版时传入新的 `--engine-base` 或 `--api-base`。只挑选了部分修复时继续保留原基底。新基底必须是候选提交的祖先。

对于 NVRTC，先在 `migration/nvrtc` 上验证编译器、缓存、驱动接口和图回放，再逐类迁移内核。每批都要对照正确性、首轮编译时间、稳态速度和显存。旧的预编译路线保持可用，直到迁移验收通过。

## 准备候选版

### 在推进稳定分支前验收

以下以尚未发布的 0.3.10 为例。三个仓库都检出 `release/v0.3.10`，两个组件放在主仓的 `src` 下。组件分支必须包含各自稳定线的全部历史，仅移植相同内容不会建立 Git 祖先关系。可先用 `git -C src/exllamav3 merge-base --is-ancestor localllm HEAD` 检查引擎，对 TabbyAPI 做同样检查。两个命令都应返回 0。使用 `--rc` 时清单标为 `candidate`，不占用正式标签。每次重试选用新的输出路径。

如已备有 Unbound 和 65K 提案头，可以在同一个 PowerShell 会话中先指定下列路径。这样隔离环境里的真实分词器、系统提示词对齐、特殊 token 和提案头测试可以读取模型。只安装了引擎和接口时，报告会逐项注明缺失的测试资产。

```powershell
$models = (Resolve-Path -LiteralPath .\models).Path
$env:EXL3_TEST_MODEL_DIR = Join-Path $models 'Qwen4-35B-N20B-A3B-Unbound-v1.4-EXL3-SC-4.22bpw-H8-V8-NG8'
$env:EXL3_TEST_TOKENIZER_CONFIG = Join-Path $env:EXL3_TEST_MODEL_DIR 'tokenizer_config.json'
$env:EXL3_DRAFT_PROPOSAL_HEAD = Join-Path $models 'Qwen4-35B-A3B-ProposalHead-65K-4bpw.safetensors'
```

先运行主仓测试，再生成清单、补丁、Wheel、两个 Git bundle 和验收报告。

```powershell
python -m unittest discover -s tests
python tools/release.py candidate --version 0.3.10 --rc --out tmp/rc0310 --apply
python tools/release.py verify --lint --artifacts tmp/rc0310/artifacts
```

核对回归结果、跳过项和补丁内容，按[试用指南](rc-0.3.9.md)调用 `tools/smoke_profile.py`。该脚本可直接接收 `tmp/rc0310/artifacts` 下的 Wheel。审核并提交主仓变更后执行打包。

```powershell
python tools/pack_candidate.py --candidate tmp/rc0310 --out tmp/LocalLLM-v0.3.10-rc1-win-x64.zip
```

包中只写入主仓提交的文件、锁定的三个构建资产、主仓提交号和文件校验值。解压后在新的短目录执行 `setup.ps1` 和 `setup.ps1 -CheckOnly`。另外用空目录检查 `-Source Patch` 路径。正式发布前，把已验收的两个组件提交推进至对应 `localllm`，使用相同版本号和同一个 Wheel 重新执行不带 `--rc` 的候选命令。核对正式清单、安装入口和说明文档后再创建公开标签。

### 正式版清单

使用独立的发版工作树，先让两份组件都位于已审查的候选提交。正式候选要求两个组件的本地 `localllm` 指向它们。工作树里的配置、未跟踪文件和已安装包不会被混入构建。Windows 构建环境沿用项目主文档，另需 pytest、Ruff、httpx、zstandard 及两个组件的测试依赖。可设置 `VCVARS64`、`CUDA_HOME`、`CLANG_CL` 指向本机工具链。建议使用较短的编译目录。

以下用尚未发布的版本号演示。命令不会推送、创建标签或发布 GitHub Release。

```powershell
python -m unittest discover -s tests -p test_maintenance.py
python tools/release.py candidate --version 0.3.10 --out tmp/release-0310
```

1. 验证提交、上游基底和暂存状态，按提交生成两份带二进制差异的补丁，并在全新索引重放。
2. 对源码运行 AST 重复定义和 Ruff 未定义名称检查。历史审计不追溯修改旧版本。新候选必须通过检查。
3. 在临时目录从 Git 对象构建 Python 3.12、torch 2.11.0+cu130 的 Windows Wheel，包含 sm_86、sm_89、sm_120 及前向 PTX。工具检查 CUDA 载荷和内核资源。已有按该步骤构建的候选可用 `--wheel` 传入。
4. 在隔离进程里从 Wheel 导入引擎，运行引擎、分词器、TabbyAPI 和混合位宽回归。核对跳过项。另可使用 [CPU 并发复测工具](../tools/check_tokenizer_concurrency.py) 与本地 Qwen 分词器，交错验证长短请求、两种特殊标记模式和重复请求的完整 token 序列，具体命令见[档位指南](rc-0.3.9.md#并发分词复测)。
5. 检查候选目录下的 `versions.json`、`patches`、`artifacts`、`tests/report.json`、`checks.json` 与 `SHA256SUMS.txt`。在独立的主仓发版分支使用 `--apply` 可以写回清单及补丁，或自行复制这三个文件。补丁按字节生成，无需经过 PowerShell 重定向。

如果编译已结束但封装失败，保留本机可信的临时目录。可用 `python tools/build_wheel.py --version 0.3.10 --repo src/exllamav3 --work tmp/w --resume <构建时打印的六位目录名> --out tmp/rebuilt` 恢复。脚本会逐文件核对同一个提交的输入，然后复用已有编译产物。重新生成的 Wheel 仍需传入 `candidate --wheel` 完成回归。报告中 `passed`、`skipped` 统计顶层用例，`subtests` 单独记录 pytest 的子测试。

仅准备功能分支时，使用 `--preview feature/kfc --version 0.3.8.4+kfc.1`。预览允许额外加 `--source-only` 只准备源码与补丁，此结果不能当作已验收的二进制发布。正式版本的清单先记录校验过的 Wheel，若附带单独分发的模型或草稿资产，发布前另行确认对应版本和摘要。

## 发布、比较和回退

发布前按清单逐项复核。先将两个组件的已验收提交推到各自 Fork 的 `localllm`，为清单指定的 SHA 创建 `localllm-v<版本>` 标签并核对远端。再将主仓候选合并、标记 `v<版本>` 并上传本次验收的文件。组件本次无改动时可在同一提交新增版本标签。不要移动历史发布标签。发布后从空目录重新执行安装和验证。

```powershell
python tools/release.py changes 0.3.8.3 0.3.8.4 --out tmp/delta-0384
git -C src/exllamav3 log --oneline localllm-v0.3.8.3..localllm-v0.3.8.4
git -C src/tabbyAPI diff --stat localllm-v0.3.8.3 localllm-v0.3.8.4
```

回退时在独立目录检出所需的主仓标签，使用该标签自带的 `setup.ps1` 与对应的 Wheel。早期版本会走原有的官方基底加补丁路径。保留当前目录和本地配置，先验证旧版再切换运行入口。跨版本排查时可以在独立开发工作树用 `git bisect` 缩小范围。
