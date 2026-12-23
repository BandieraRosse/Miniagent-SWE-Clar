# 复现指南

[首页](README.md) · [数据与统计口径](docs/data.md) · [逐批记录](docs/sweclar.md) · [裁决记录](docs/sweclar-adjudication.md) · [Pi-Matched 对照](docs/pi-matched.md)

## 1. 离线验证

在仓库根目录使用 Python 3.10–3.13（原实验使用 3.12.13）。此步骤仅依赖标准库，不访问网络、Docker 或模型配置。

```bash
python -I -S -B verify.py
python -m experiments.replication_snapshot dev ../sweclar-dev-066
python -m experiments.replication_snapshot formal ../sweclar-formal-066
```

两个快照输出路径必须尚不存在。首条命令一次性校验全部八份 SHA-256 清单、两套 0.6.6 源码快照、初始冻结对照（222/224 CS 与 220 RU）、0.6.6 阶段补跑（245/245 RU 与 233/245 严格 CS）、两版 P0/P1 复核（490/490 RU 与 23 项争议三次盲复核）、课程裁决版 `P1-adjudicated-v1`（489/490 裁决 CS），以及 Pi-Matched 自动复核与课程裁决表，全部与归档文件逐字节核对一致。这能验证所有公开数值如何得出分析结论，无法从脱敏分数重新判定原始答案。

若要分阶段独立重算各份报告或导出 CSV，请在仓库根目录执行（请使用全新输出路径）：

```bash
# 1) 0.6.6 首次冻结与跨版本配对报告
python -m experiments.replication_compare experiments/results/refresh-main-066.json \
  experiments/results/refresh-direct-066.json experiments/results/refresh-static-066.json \
  --include-history-supplements --output ../contrast.json
cmp ../contrast.json experiments/results/refresh-contrast-066.json

# 2) 0.6.6 阶段补跑（245 正式 + 10 开发）复算与 CSV 导出
python -B -m experiments.recovery_report experiments/results/recovery-066.json \
  --csv ../recovery-066.csv

# 3) 0.5.3 + 0.6.6 两版 P0/P1 三次盲复核（490 正式条件）离线校验
python -B -m experiments.legacy_report experiments/results/review-053-066.json

# 4) 课程裁决版 P1-adjudicated-v1 离线校验并导出 490 行答卷表与 2490 行单元表
python -B -m experiments.adjudicated_report --csv ../adjudicated-csv

# 5) Pi-Matched 外部基线离线单测、交互页重建与课程裁决复算
(cd experiments/results/pi-matched && python -B -m unittest test_report)
(cd experiments/results/pi-matched && python -B course.py)
```

可选代码回归需要先在虚拟环境安装 `python -m pip install 'prompt-toolkit>=3.0.43,<4' ruamel.yaml==0.19.1`，再执行 `python -m unittest discover -s tests -q`。根目录的测试覆盖实验、补跑/复核/裁决模块与相关运行时，不包括完整主仓库的安装发布环境。

## 2. 源码出处与脱敏

本归档对应以下三条源码谱系：
- **MiniAgent 0.5.3**：基线提交 `388aeaa`；四批正式运行（`formal-v2`、`dynamic-v4-holdout`、`workflow-g0`、`workflow-comparison-v5`）分别对应原实验提交的独立冻结目录，根目录保存 0.5.3 最终实验实现及全部后续分析器。
- **MiniAgent 0.6.6**：将 0.6.6 核心 `6a2dba3` 与两个时点的实验模块叠加（原始冻结实验提交为 `b9e47f7`，后续补跑、P1 与裁决分析提交至 `53dc962`）。公开版以[正式文件树](frozen/formal/)为共用底本，开发阶段仅存差异，重建时按各自清单精确选取文件。请在仓库根目录运行重建和报告工具，切换到**生成的完整目录**运行候选。
- **外部基线 Pi-Matched**：固定上游 [SWE-Clar `6de08a3cf1a2c1e0e8ee4effe75346a92ebef712`](https://github.com/upwork/SWE-Clar/tree/6de08a3cf1a2c1e0e8ee4effe75346a92ebef712) 与其中的 Pi `0.73.1`，不改动上游工作树，由 [experiments/pi_matched/prepare.py](experiments/pi_matched/prepare.py) 在独立目录生成 49 文件的受限覆盖层（全部文件 SHA-256 记录在 `experiments/results/pi-matched/pi.json` 的 `manifest.files`）。

|快照|实验提交|文件|原始清单 SHA-256|公开清单 SHA-256|
|---|---|---:|---|---|
|dev|`d94da62`|184|`b0a52a53fbd33b5225a2e6198846b70f11000d314f8cb54a5a428e23926e04b0`|`d5d5fd9282802ee7ea9af5be9312d13c3c18cda30e7b2c55682e7dec5fb21f35`|
|formal|`b18cc79`|187|`410077b377704910046778ef71e5e634024bdf4022f1b15cd032924e5cb9b894`|`7fda02b626253ee02cb507641621665b0aaed02979a35f5571f9232f5276e651`|

两套清单各有六个文件变动，涉及 `config.py`、`updates.py` 及四份端点相关测试。原部署主机统一换成保留域名 `relay.example.invalid`。原始清单仅含提交号和文件摘要。公开版读取器按公开清单验证，无法用该目录冒充当年的原件。实验提示、策略、题目划分和已发布的数值文件均未修改。配置变动后的新报告应独立保存。

## 3. 真实运行环境

原实验为 WSL 2、Ubuntu 26.04 amd64、16 逻辑处理器、约 15 GiB 内存、Python 3.12.13、Docker Engine 29.1.3、Buildx 0.30.1、Node 22.22.1。使用 Linux 文件系统。批处理依赖 POSIX 进程组和文件锁。以下为 Bash，需有 Git、uv 和获准使用的 Docker。原环境的系统 Python 3.14 缺少部分匹配的依赖包。

```bash
ARCHIVE="$PWD"
BASE="$HOME/research"
mkdir -p "$BASE"
RELEASE="$BASE/SWE-Clar"
DATA="$RELEASE/SWE-Clar"
PY="$BASE/sweclar-py312/bin/python"
RESULTS="$BASE/sweclar-results"
mkdir -m 700 "$RESULTS"
git clone https://github.com/upwork/SWE-Clar.git "$RELEASE"
git -C "$RELEASE" checkout --detach 6de08a3cf1a2c1e0e8ee4effe75346a92ebef712
uv venv --python 3.12.13 "$BASE/sweclar-py312"
uv pip install --python "$PY" -r "$RELEASE/harness/requirements-dev.txt"
uv pip install --python "$PY" 'prompt-toolkit>=3.0.43,<4' ruamel.yaml==0.19.1
npm ci --prefix "$RELEASE/harness/pi" --no-audit --no-fund
export PYTHONPATH="$RELEASE/harness"
(cd "$RELEASE" && "$PY" tools/validate_dataset.py && "$PY" validation/verify.py)
"$PY" experiments/sweclar/check_inputs.py --dataset "$DATA"
"$PY" -m experiments.sweclar.check_branches --dataset "$DATA" --task SWECLAR-013
```

在受信任的评测环境按[上游构建流程与本地预检](docs/sweclar.md#本地复现)准备回环镜像仓库及 013 基础环境。以下步骤会构建镜像。候选只读调查公开文件，编码阶段仅提供文件工具，官方容器独立验收。不要把模型配置、宿主目录或 Docker socket 挂入候选容器。

```bash
umask 022
"$PY" "$DATA/environments/build.py" --output "$BASE/sweclar-build" --task SWECLAR-013
for part in pilot formal holdout; do
  target="$BASE/build-$part"
  mkdir -m 700 "$target"
  cp -r "$BASE/sweclar-build/profiles" "$target/"
  "$PY" -m experiments.sweclar.build_pilot --release "$RELEASE" --split "$part" --output "$target"
done
"$PY" - "$BASE" <<'PY'
from pathlib import Path
import json, sys
root = Path(sys.argv[1])
def catalog(part):
    return json.loads((root / ("build-" + part) / "catalog.json").read_bytes())
a, b = catalog("formal"), catalog("holdout")
if a["tasks"].keys() & b["tasks"].keys():
    raise ValueError("overlapping task sets")
a["tasks"].update(b["tasks"])
if len(a["tasks"]) != 49:
    raise ValueError("expected 49 tasks")
with (root / "catalog-49.json").open("x", encoding="utf-8") as f:
    json.dump(a, f)
PY
```

## 4. 重新请求模型与导出

此处开始涉及外部服务和费用。使用自己的安全凭据注入机制设置 `SWECLAR_API_KEY` 和 `MODEL_BASE_URL`，不要在命令历史、代码或报告里记录密钥。所有实验（MiniAgent 0.5.3、0.6.6 与 Pi-Matched）的候选、模拟客户、监督与评分均采用 `gpt-5.6-luna`、Chat Completions、候选推理档 `high`、最大输出 `16384` token。更换供应商或模型应标为独立复测。核对上游配置中的角色和凭据环境变量名，配置与结果放在 Git 之外。

```bash
CFG="$RESULTS/model.json"
"$PY" "$RELEASE/tools/configure_model.py" --api chat --base-url "$MODEL_BASE_URL" \
  --model gpt-5.6-luna --output "$CFG"
DEV="$(cd ../sweclar-dev-066 && pwd)"
FORMAL="$(cd ../sweclar-formal-066 && pwd)"
run_stage () {
  local stage="$1" source="$2" catalog="$3" run="$RESULTS/$1"
  (cd "$source" && SWECLAR_RUNTIME_CATALOG="$catalog" "$PY" -m experiments.replication \
    --stage "$stage" --workers 2 --ramp 0 --seconds 28800 \
    --config "$CFG" --release "$RELEASE" --output "$run") || return 1
  (cd "$ARCHIVE" && "$PY" -m experiments.replication_report "$run" \
    --source "$source" --output "$RESULTS/$stage.json")
}
run_stage refresh-dev "$DEV" "$BASE/build-pilot/catalog.json"
```

检查开发批、预算和评分可用性后再分别运行以下三批。例子将并发降至 2，八小时是单次派发上限，未必跑完。按相同目录与配置续跑，保留已完成条件。未齐时先核对调度和中断，避免用残缺报告覆盖完整报告。原实验自适应主批使用 `--workers 28 --adaptive --ramp 120`，每条件候选和评分各限 1800 秒，详见[调度和补判](docs/sweclar.md#新版调度及续跑)。

```bash
run_stage refresh-main "$FORMAL" "$BASE/catalog-49.json"
run_stage refresh-direct "$FORMAL" "$BASE/catalog-49.json"
run_stage refresh-static "$FORMAL" "$BASE/catalog-49.json"
```

新导出保留新配置指纹。跨版本工具要求历史和新输入满足匹配条件，遇到不一致请分开报告。禁止用当前模型生成的结果回填历史缺失项。0.5.3 各轮复测按[协议 2](docs/sweclar.md#正式实验协议-2)、[协议 4](docs/sweclar.md#协议-4-复现)和[协议 5](docs/sweclar.md#协议-5-的开发和三组对照)执行。早期批次的原始私有工作区与临时压缩包不随仓库提供。

### 4.1 MiniAgent 0.6.6 阶段断点补跑（`recovery-066`）

当首次冻结存在因网络中断、超时或达到 40 轮上限导致未完成的阶段时，按中断阶段定位补跑清单（原实验涉及 26 个正式条件与 2 个开发条件，均写入独立目录 `~/research/sweclar-results/recovery-066-v1`，不覆盖首轮原始目录；详见 [docs/sweclar.md#066-阶段补跑](docs/sweclar.md#066-阶段补跑)）：

- **固定参数**：沿用 `6a2dba3` 核心、`b18cc79` 适配器与三轮上限；首轮补跑 `--workers 18`，单条件限时 2700s、主循环上限 80、停滞阈值 6、网络超时 300s、重试 3 次；对仍中断的 4 个编码断点使用 Agent 原生会话续跑（`recovery_resume.py`，续跑上限 120 轮，无新增提示）。
- **配置与路径说明**：原脚本默认读取 `~/research/luna-013.json` 并校验原运行配置 SHA-256（`641f4c31...`）；在新环境独立复测时，请在脚本常量中指向自有 `CFG`/`SOURCE`/`CAT` 并移除原端点配置哈希锁定，运行前由受信任启动器通过标准输入传入 `SWECLAR_API_KEY`。

```bash
"$PY" experiments/recovery_run.py check
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/recovery_run.py run --workers 18
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/recovery_resume.py resume
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/recovery_grade.py grade 1600
"$PY" experiments/recovery_verify.py             # 正式集容器验收（可加 --snapshot 验收断点现场）
"$PY" experiments/recovery_verify.py --dev       # 开发集容器验收
"$PY" experiments/recovery_extract.py "$RESULTS/recovery-066-raw.json"
"$PY" -m experiments.recovery_report "$RESULTS/recovery-066-raw.json" \
  --output "$RESULTS/recovery-066.json" --csv "$RESULTS/recovery-066.csv"
```

## 5. 复现 MiniAgent 0.5.3 补跑与两版 P0/P1 三次盲复核

完整协议见 [experiments/legacy-protocol.md](experiments/legacy-protocol.md)。对 0.5.3 历史四批纳入 12 次首请求零输出补测后的 43 个缺失条件（2 次澄清、7 次答卷、40 次编码），复用对应批次原始源码与冻结对话，唯一候选参数调整为经原有 `run_branch` 接口传入 `max_rounds=sys.maxsize`（解除默认 40 次主循环限制，其余三轮对话、1800s 限时、网络与停滞设置均不变）。对两版 23 个带 `reference_conflict` 标记的单元，重建冻结评分请求（不含版本、组名、原判与代码成绩），各独立盲评三次，至少两次无冲突且同分才自动采纳。

```bash
"$PY" experiments/legacy_recover.py check
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/legacy_recover.py run 1 20
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/legacy_grade.py grade 2400
"$PY" experiments/legacy_verify.py workflow-comparison-v5 3200   # 按批次执行容器验收
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/legacy_review.py review
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/legacy_missing.py missing reviews 2 4
"$PY" experiments/legacy_review.py export "$RESULTS/reviews-053-066.json"
"$PY" experiments/legacy_extract.py "$RESULTS/legacy-053-raw.json"
"$PY" -m experiments.legacy_report "$RESULTS/legacy-053-raw.json" \
  "$RESULTS/reviews-053-066.json" "$RESULTS/review-053-066.json" "$RESULTS/scores-053-066.csv"
```

课程裁决版 `P1-adjudicated-v1` 在冻结的 `review-053-066.json` 之上叠加独立决策日志 `experiments/results/decisions-053-066.json`（只处理自动复核仍未决的 17 个单元，锁定已通过自动复核的 6 项），可完全离线复算：

```bash
"$PY" -B -m experiments.adjudicated_report --csv "$RESULTS/adjudicated-csv"
```

## 6. 复现 Pi-Matched 外部基线

详细实验设计与双口径结果见 [docs/pi-matched.md](docs/pi-matched.md) 与 [experiments/results/pi-matched/METHOD.md](experiments/results/pi-matched/METHOD.md)。全部构建与运行脚本位于 [experiments/pi_matched/](experiments/pi_matched/)。

### 6.1 构建受限覆盖层（不修改上游 SWE-Clar）

1. 确保已按第 3 节在 `$BASE/SWE-Clar` 检出上游提交 `6de08a3cf1a2c1e0e8ee4effe75346a92ebef712` 并完成 `npm ci --prefix "$RELEASE/harness/pi"` 与 49 题镜像构建（`$BASE/catalog-49.json`）。
2. 准备好 `$BASE/luna-013.json`（模型配置，角色均为 `gpt-5.6-luna`，`api_key_env="SWECLAR_API_KEY"`；新环境独立复测时请调整 `prepare.py` 中的路径和原配置 SHA-256 断言）。
3. 运行 `experiments/pi_matched/prepare.py` 在 `$BASE/sweclar-results/pi-matched-v1/harness` 生成 49 文件受限覆盖层并写入 `manifest.json`：
   - `pi/runner.mjs`：移除 `createBashToolDefinition`；强制 `thinkingLevel = "high"`、`max_tokens / max_completion_tokens = 16384`；拒绝超过 600 字符的客户消息；请求前校验工具白名单（澄清：`read`/`message_client`/`finish_clarification`；测验：`read`/`submit_audit_answers`；编码：`read`/`edit`/`write`/`submit_delivery`）。
   - `runtime/execution.py` 与 `prompts.py`：移除 Bash 权限声明与命令自测提示，明示最多 3 次获批客户答复、单条 600 字符上限与第 3 轮后自动冻结。
   - `runtime/step_engine.py`：设置 `dialogue_round_limit = 3`，第 3 轮获答后直接 `_freeze`，并对超长消息抛错拒收。

```bash
"$PY" experiments/pi_matched/prepare.py
# 离线校验 013 初始化、3 轮预算冻结、prompts 无 bash 及 Docker 可用性
"$PY" experiments/pi_matched/run.py check
```

### 6.2 正式运行 49 题、补判、三次盲复核与离线汇总

任务顺序固定于 [experiments/pi_matched/tasks.json](experiments/pi_matched/tasks.json)（与 MiniAgent 0.6.6 主批一致，`SWECLAR-030` 首个执行，其余 48 题按并发上限 20 推进）。每个条件落盘 `protocol.json`、`sessions.sqlite3`、`audit.json`、`metrics.json` 与 `grading/`。

```bash
# 1) 首个正式任务（SWECLAR-030），随后派发其余 48 题（并发上限 20）
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/pi_matched/run.py new SWECLAR-030
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/pi_matched/run.py new

# 2) 只读巡检进度与容器验收核对（不访问模型或密钥）
"$PY" experiments/pi_matched/watch.py
"$PY" experiments/pi_matched/delivery.py

# 3) 如遇中断，仅恢复未完成检查点或补齐缺失单元初判（不重跑已完成代码或答卷）
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/pi_matched/run.py resume SWECLAR-XXX
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/pi_matched/finish.py grade 8 SWECLAR-XXX

# 4) 对 reference_conflict 标记单元执行 3 次独立盲复核
printf '%s\n' "$SWECLAR_API_KEY" | "$PY" experiments/pi_matched/review.py review

# 5) 全量核验模型参数、工具白名单（Bash=0）、冻结摘要与 3 票复核，导出脱敏 pi.json
"$PY" experiments/pi_matched/extract.py
"$PY" experiments/pi_matched/design_check.py   # 可选：汇总工具调用序列与控制器改选次数

# 6) 离线生成自动口径 CSV、HTML 交互页与课程裁决子表
cd experiments/results/pi-matched
"$PY" -B -m unittest test_report
"$PY" -B view.py
"$PY" -B course.py
```

## 7. 可复现边界说明

- **可逐字节精确复现**：从全部公开 JSON/CSV 出发的统计汇总、配对均差、10,000 次重采样 95% 区间（种子 `20261222`）、McNemar 双侧精确检验、未决上下界、课程裁决派生表及两套脱敏源码快照重建，均由 `python -I -S -B verify.py` 逐字节校验。
- **非确定性部分**：重新调用远端大语言模型存在采样随机性、服务时段波动和网络中断差异；替换中转端点或模型版本应标注为独立复测，不得用新运行覆盖历史冻结档案。私有原始会话、模拟客户文本与隐藏验收材料按上游许可与隐私边界不随公开仓库分发。
