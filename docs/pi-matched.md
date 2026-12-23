# Pi-Matched 外部基线评测与复现说明

[首页](../README.md) · [复现指南](../REPRODUCIBILITY.md) · [数据字典](data.md) · [两版裁决记录](sweclar-adjudication.md) · [交互式结果页](../experiments/results/pi-matched/results.html)

**2026-12-22 补充实验。** 在相同的 49 道 SWE-Clar Python Web 任务（249 个需求单元）上，以受限协议运行官方 SWE-Clar 运行器中的外部基线 **Pi 0.73.1**（`Pi-Matched`），与 MiniAgent 0.6.6 的 G1（自由澄清）、G2-W（主流程优先）、G2-W+（精简提问）进行同题配对对照。

## 1. 受限协议与对齐边界

实验不修改上游 [SWE-Clar](https://github.com/upwork/SWE-Clar/tree/6de08a3cf1a2c1e0e8ee4effe75346a92ebef712) 仓库，而是由 [prepare.py](../experiments/pi_matched/prepare.py) 在独立目录构建 49 个文件的受限覆盖层（全部文件 SHA-256 固化于 [pi.json](../experiments/results/pi-matched/pi.json) 的 `manifest.files`），并对上游运行器施加以下 4 处精确补丁：

1. **模型与推理预算对齐（`pi/runner.mjs`）**：候选阶段强制 `reasoning_effort = "high"`、`max_tokens / max_completion_tokens = 16384`，模型为 `gpt-5.6-luna`（Chat Completions）；每次发请求前校验实际参数与允许工具列表，异常即中止。
2. **禁止编码期命令行自测（`pi/runner.mjs`、`runtime/execution.py`、`prompts.py`）**：从编码会话移除 `createBashToolDefinition`（Bash 工具），仅保留 `read`、`edit`、`write`、`submit_delivery`，并同步更新编码系统提示。
3. **三轮获答上限与单条 600 字符限制（`pi/runner.mjs`、`runtime/step_engine.py`、`prompts.py`）**：将 `BudgetState.dialogue_round_limit` 设为 `3`，第 3 次获批客户答复后直接冻结会话；单条客户消息超过 600 字符由工具与步进引擎双重拒收；允许模型提前结束。
4. **独立评分与冻结上下文分支（`run.py`）**：将 `engine.audit_judge` 置空，改为调用与 MiniAgent 相同的独立评分脚本（[experiments/sweclar/grade.py](../experiments/sweclar/grade.py)）读取冻结答卷与目标需求单元评分；理解测验与编码从同一冻结上下文出发，编码不接收测验题或答卷。

**保留的系统差异（不作因果拆分）：** Pi 保留原提示（允许单轮合并紧密相关问题）和澄清阶段的公开工具观察；MiniAgent 各阶段重建会话，仅把公开任务与已批准问答传入编码分支，且工具集为严格文件工具（含检索与补丁工具）。两者均使用独立容器执行官方隐藏验收。详见 [Pi 与 MiniAgent 设计对照](../experiments/results/pi-matched/Pi与MiniAgent设计对照.md) 和 [评测方法](../experiments/results/pi-matched/METHOD.md)。

## 2. 执行与评分核验摘要

- **任务顺序与并发**：013 用于离线初始化与预算检查；正式 49 题按 [tasks.json](../experiments/pi_matched/tasks.json) 顺序派发（与 MiniAgent 0.6.6 主批一致，`SWECLAR-030` 首个执行，其余 48 题按并发上限 20 推进）。恢复仅针对中断或缺失评分支点，正常验收失败全部保留。
- **行为与合规核验（[extract.py](../experiments/pi_matched/extract.py)）**：49 题共记录 **580 次候选请求**，参数全部为 `gpt-5.6-luna` / `high` / `16384`；**Bash 调用为 0**；单条消息均不超过 600 字符、获答轮数均不超过 3 轮；49 份代码均完成官方容器验收，无 `evaluation_incomplete` 或跳过单元。
- **争议复核**：249 个需求单元中，247 项初判无冲突；仅 `SWECLAR-045 / RU-001` 与 `SWECLAR-068 / RU-005` 标记 `reference_conflict`。经 [review.py](../experiments/pi_matched/review.py) 各做 3 次独立盲复核后，6 张复核票均仍标冲突（045 为 `0.5 / 0.5 / 0`，068 为 `0 / 0 / 0`），按自动口径（至少两次无冲突且同分才采纳）均保持未决，详见 [判分记录](../experiments/results/pi-matched/判分记录.md) 与 [flags.csv](../experiments/results/pi-matched/flags.csv)。

## 3. 实验结果（双口径完整呈现）

### 3.1 自动复核口径（主对照，双方统一自动规则）

数据来源：[summary.csv](../experiments/results/pi-matched/summary.csv)、[contrasts.csv](../experiments/results/pi-matched/contrasts.csv)。CS 与 RU 先在题内平均再按题等权；整份答卷任一单元未决则整题 CS 留空；上下界将未决单元分别取 0 与 1 按全 49 题计算。

| 组别 | 自动复核 CS（有效题） | 四组共同 46 题 CS | 49 题 CS 范围 | 49 题 RU（通过单元/249） | 整题通过 IS | 平均获答轮数（三轮用尽） | 提问/回复均值（字符） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Pi-Matched | 66.12%（47） | 65.60% | 65.87%～66.68% | 69.32%（173/249） | 20/49（40.82%） | 2.24（19/49） | 990 / 3724 |
| MiniAgent 0.6.6 G1 | 52.07%（48） | 51.29% | 51.00%～51.41% | 54.29%（136/249） | 6/49（12.24%） | 1.88（17/49） | 512 / 2729 |
| MiniAgent 0.6.6 G2-W | 63.24%（47） | 62.66% | 62.30%～63.52% | 74.83%（187/249） | 22/49（44.90%） | 2.29（25/49） | 548 / 5226 |
| MiniAgent 0.6.6 G2-W+ | 62.97%（46） | 62.97% | 62.18%～63.40% | 73.16%（183/249） | 18/49（36.73%） | 2.27（28/49） | 348 / 4259 |

**同题配对差（Pi-Matched 减对照组，百分点；95% 重采样区间按题抽样 10,000 次，种子 `20261222`）：**

| 对照组 | CS 均差（对数，95% 区间） | RU 均差（49 对，95% 区间） | IS 差（胜/平/负，McNemar 双侧 p） |
| --- | ---: | ---: | ---: |
| G1 自由澄清 | +14.01（47，+8.44 至 +19.72） | +15.03（+5.78 至 +24.76） | +28.57（14 / 35 / 0，p = 0.00012） |
| G2-W 主流程优先 | +2.87（47，−2.80 至 +9.11） | −5.51（−13.47 至 +2.11） | −4.08（4 / 39 / 6，p = 0.7539） |
| G2-W+ 精简提问 | +2.63（46，−3.68 至 +9.22） | −3.84（−11.56 至 +3.95） | +4.08（8 / 35 / 6，p = 0.7905） |

### 3.2 课程裁决口径（与 `P1-adjudicated-v1` 对齐）

按与两版裁决一致的非盲 AI 辅助规则并经作者确认：`SWECLAR-045 / RU-001` 计 `0.5` 分（覆盖 8 类操作与状态规则，遗漏保留 JSON 控制台和本地 SQLite 服务），`SWECLAR-068 / RU-005` 保留未决（客户允许宽屏 `desktop` 而参考接口固定 `mobile`）。数据来源：[课程裁决/判分结论.md](../experiments/results/pi-matched/课程裁决/判分结论.md)、[课程裁决/summary.csv](../experiments/results/pi-matched/课程裁决/summary.csv)、[课程裁决/contrasts.csv](../experiments/results/pi-matched/课程裁决/contrasts.csv)。

| 组别 | 裁决 CS（有效题） | 四组共同 47 题 CS | 49 题 CS 范围 | 49 题 RU | 整题通过 IS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pi-Matched | 65.99%（48） | 65.48% | 66.07%～66.48% | 69.32% | 20/49（40.82%） |
| MiniAgent 0.6.6 G1 | 51.00%（49） | 50.20% | 51.00%～51.00% | 54.29% | 6/49（12.24%） |
| MiniAgent 0.6.6 G2-W | 63.11%（49） | 62.18% | 63.11%～63.11% | 74.83% | 22/49（44.90%） |
| MiniAgent 0.6.6 G2-W+ | 63.68%（48） | 63.12% | 62.79%～63.20% | 73.16% | 18/49（36.73%） |

**裁决口径 CS 配对差（Pi-Matched 减对照组，百分点；RU 与 IS 数值不变）：**

- 相对 **G1**：+14.97（48 对，95% 区间 +9.31 至 +20.94）
- 相对 **G2-W**：+3.23（48 对，95% 区间 −2.47 至 +9.34）
- 相对 **G2-W+**：+2.36（47 对，95% 区间 −3.90 至 +8.90）

**跨实验背景（非配对）：** 原论文 [SWE-Clar 表 6](https://arxiv.org/pdf/2610.31854#page=16) 中标准协议 Pi（100 题、512 单元、最高推理档、不限轮数、允许编码期 Bash 自测）为 CS 71.80%、RU 82.70%、IS 49.00%。因题集、环境覆盖、预算、自测权限均不同且论文未公开逐题原始分，此行仅作跨实验参照，不能与本地 49 题直接配对。

## 4. 关键行为观察与局限

- **工具轨迹**：在禁用 Bash 后，Pi 在 49 题中有 47 题在写入/编辑后发起了读取，30 题出现编辑—读取—再编辑序列（[design_check.py](../experiments/pi_matched/design_check.py)）。
- **结论边界**：在相同 49 题与受限预算下，Pi 显著领先自由澄清 G1（多通过 14 题，RU 高 15.03 个百分点）；但与主流程优先策略 G2-W / G2-W+ 相比，CS、RU、IS 的配对 95% 区间均跨零，尚不能证明哪一套系统总体更强或等效。任务此前已用于策略探索、仅单次交付且无真人作答时间观测。

## 5. 离线核验与完整复现入口

```bash
# 1. 在仓库根目录执行一键离线核验（含 Pi-Matched 自动口径与课程裁决口径）
python -I -S -B verify.py

# 2. 单独运行 Pi-Matched 复算测试、生成交互页与重算课程裁决表
cd experiments/results/pi-matched
python -B -m unittest test_report
python -B view.py
python -B course.py
```

真实运行（构建受限覆盖层、检查 013、派发 49 题、补判与三次盲复核、提取 `pi.json`）的完整命令见 [REPRODUCIBILITY.md 第 6 节](../REPRODUCIBILITY.md#6-复现-pi-matched-外部基线)。
