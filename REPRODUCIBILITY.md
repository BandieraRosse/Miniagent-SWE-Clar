# 复现指南

[首页](README.md) · [数据与统计口径](docs/data.md) · [逐批记录](docs/sweclar.md)

## 1. 离线验证

在仓库根目录使用 Python 3.12 或 3.13。此步骤仅依赖标准库，不读取模型配置。

```bash
python -I -S -B verify.py
python -m experiments.replication_snapshot dev ../sweclar-dev-066
python -m experiments.replication_snapshot formal ../sweclar-formal-066
```

两个输出路径必须尚不存在。首条命令检查五份文件清单、两套源码、10 个开发与 245 个正式条件的分配，以及 222 份 CS 和 220 份 RU。最后应显示 `Cross-version report matches byte for byte`。这能验证现有记录如何得到分析结论，无法从脱敏分数重新判定原始答案。

若要独立生成报告，在全新的输出位置运行以下命令。包含历史补测时，主结果仍保留首次记录，敏感性结果另列。

```bash
python -m experiments.replication_compare experiments/results/refresh-main-066.json \
  experiments/results/refresh-direct-066.json experiments/results/refresh-static-066.json \
  --include-history-supplements --output ../contrast.json
cmp ../contrast.json experiments/results/refresh-contrast-066.json
```

可选代码回归需要先在虚拟环境安装 `python -m pip install 'prompt-toolkit>=3.0.43,<4' ruamel.yaml==0.19.1`，再执行 `python -m unittest discover -s tests -q`。根目录的测试覆盖实验与相关运行时，不包括完整主仓库的安装发布环境。

## 2. 源码出处与脱敏

原始实验提交为 `b9e47f7`，0.5.3 基线为 `388aeaa`。复测将 0.6.6 核心 `6a2dba3` 与两个时点的实验模块叠加。公开版以[正式文件树](frozen/formal/)为共用底本，开发阶段仅存差异，重建时按各自清单精确选取文件。请在仓库根目录运行重建和报告工具，切换到**生成的完整目录**运行候选。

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

此处开始涉及外部服务和费用。使用自己的安全凭据注入机制设置 `SWECLAR_API_KEY` 和 `MODEL_BASE_URL`，不要在命令历史、代码或报告里记录密钥。模型采用 `gpt-5.6-luna`、Chat Completions、候选推理档 high、最大输出 16384。客户、监督和评分也使用 Luna。更换供应商或模型应标为独立复测。核对上游配置中的角色和凭据环境变量名，配置与结果放在 Git 之外。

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
