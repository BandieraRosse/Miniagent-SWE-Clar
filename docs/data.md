# 数据字典与分析口径

[首页](../README.md) · [实验协议](sweclar.md) · [两版裁决](sweclar-adjudication.md) · [Pi-Matched](pi-matched.md) · [复现](../REPRODUCIBILITY.md)

## 从题目到数据行

固定上游共 100 题。选取 python-web 的 55 题、280 个需求单元。013 用于联调，5 题开发，30 题首批，19 题曾用于独立验证。后两批在协议 5 及新版复测中合用，共 49 题、249 个需求单元，已经是见过的题目。参见[划分文件](../experiments/sweclar/split.json)和[动态验证划分](../experiments/sweclar/dynamic.json)。单个正式条件为一个版本下的一道题与一种策略组合。至多三次获答，可提前结束。同一公开输入和获批问答分别交给独立测验与编码分支，编码分支看不到测验、评分和隐藏验收。

|文件或批次|内容|
|---|---|
|[首轮](../experiments/results/round-1.sha256)|联调、开发、30 题四组、事后覆盖度、选择与问句长度分析|
|[动态复核](../experiments/results/dynamic-v4.sha256)|两轮开发与 19 题三组验证，独立存放网络补测与决策分析|
|[主流程开发](../experiments/results/workflow-dev-v3.json)|五题开发观察，不能作独立验证|
|[协议 5](../experiments/results/workflow-v5.sha256)|0.5.3 下主流程三组、历史直接开发补齐、开发及零输出补测|
|[新版开发](../experiments/results/refresh-dev-066.json)|5 × 2，G1 和 G2-W+，不进入正式统计|
|[新版主批](../experiments/results/refresh-main-066.json)|49 × 3，G1、G2-W、G2-W+ 交错，协议 5|
|[直接开发](../experiments/results/refresh-direct-066.json) / [固定排序](../experiments/results/refresh-static-066.json)|各 49，随后分时追加，协议 2|
|[配对分析](../experiments/results/refresh-contrast-066.json)|primary 保留首次结果，sensitivity 单列历史补测，含共同样本的版本间差值|
|[补判附录](../experiments/results/refresh-missing-066.json)|0.6.6 首次冻结的 39 项缺失审计及 G2-W 两份独立续判（222 -> 224 CS）|
|[0.6.6 阶段补跑](../experiments/results/recovery-066.sha256)|`recovery-066.json` / `recovery-066.html`：245 正式 + 10 开发全部完成验收，233/245 严格 CS，243/249 共同单元 CS|
|[两版 P0/P1 与裁决](../experiments/results/p1-adjudicated.sha256)|`review-053-066.json`（490/490 RU & 答卷 + 23 项争议三次盲复核）、`decisions-053-066.json` 与 `adjudicated-053-066.json`（489/490 裁决 CS）|
|[Pi-Matched 外部基线](../experiments/results/pi-matched.sha256)|`pi-matched/` 下 49 题受限 Pi 自动复核包（`pi.json`、CSV、`results.html`、`SHA256SUMS.txt`）及 `课程裁决/` 子表|

## 新版报告字段

- `stage / protocol / seed / tasks` 记录批次、协议、种子与题目。调度顺序见[生成器](../experiments/replication.py)，种子 20261222，按子集轮转组别、再混排题目。同题条件串行。
- `provenance` 保存核心提交与实验提交、清单及请求指纹。`rows` 每行用 `task + group` 定位。`input / settings` 用于核对输入、配置的一致性。
- `scores / cs` 表示各需求项的语义判分和题内平均。独立请求只看测验及其评分材料，冲突或缺项按协议记缺失。`ru_passed / ru_count` 是通过数和总需求数，`ru` 为题内比例，`resolved` 表示整题通过。IS 统计明确通过题数，缺失计未通过。
- `rounds / stop / question_chars / reply_chars` 记录获答轮次、终止与字符量。`multiple_eligible / policy_differences` 衡量多候选机会与改变模型首选的次数。字符数无法直接衡量真人作答时间。
- `usage / requests / attempts / judge_resumes / errors` 用于追查用量、请求、执行与补判。正式批记录 4819 次候选请求，不含客户、监督、评分及未落盘请求。不要据此推算完整账单。
- `dispatch / pacing` 描述调度与调速，`groups / contrasts / splits` 为分组、配对和分批汇总。内部 `null` 表示缺失，数值 0 表示实际零分。

## 补跑、两版 P0/P1、裁决与 Pi-Matched 字段说明

- **`recovery-066.json`**：`sources` 锚定五份初始 0.6.6 报告 SHA-256；`rows` 共 255 行（245 正式 + 10 开发），每行含 `stage`（补跑起点或 `null`）、`recovery`（实际补跑阶段列表）、`conflicts`、`cs`（严格均值）、`cs_common`（剔除同题各组冲突单元并集后的 243/249 共同单元均值）、`passes`（通过的 RU 列表）及 `interrupted`（17 个中断编码现场原样验收诊断）。
- **`review-053-066.json`**：`versions["053"]` 与 `versions["066"]` 各含 245 行（490/490 完整 RU 与答卷）；`reviews` 记录两版 23 个带 `reference_conflict` 单元的请求摘要、原判摘要与 69 次盲复核票（`votes`）；每行给出 `cs`（补跑后复核前严格分）、`cs_reviewed`（至少两次无冲突且同分才采纳）、`cs_min`/`cs_max`（未决取 0/1 的 49 题上下界）及 `cs_median`（三次模型判分中位数敏感性估计）。
- **`decisions-053-066.json` 与 `adjudicated-053-066.json`**：`decisions-053-066.json` 绑定 `review-053-066.json` 的 SHA-256，列出 23 个争议单元的首次带标记分值、裁决值与原因码（6 项 `repeat` 锁定自动复核结论，16 项确认分值，仅 `066 / 062 / G2-W+ / RU-004` 保留 `invoice` 未决）；派生表 `adjudicated-053-066.json` 在每行同时保留 `first`、`after_repeat`、`scores`（最终裁决分）和 `reasons`，可由 `experiments/adjudicated_report.py` 逐字节重算。
- **`pi-matched/pi.json` 与 CSV**：`manifest` 保存上游 SWE-Clar 提交号、49 题顺序、catalog/config 摘要及 49 个受限覆盖层文件的 SHA-256；`rows` 为 49 道 Pi 任务的统计与 249 个单元的初判、冲突标记、3 次盲复核票、验收通过状态、工具调用计数（`bash = 0`）与 `execution_seconds`；`mini_scores.csv`/`mini_units.csv` 提取自 `adjudicated-053-066.json` 的 0.6.6 三组（147 行 / 747 单元）；根目录 CSV 与 `results.html` 为自动复核口径，`课程裁决/` 子目录为与 `P1-adjudicated-v1` 对齐的课程裁决口径（`045/RU-001 = 0.5`，`068/RU-005` 留空）。

## 统计与局限

- **样本完整度演进**：0.6.6 首次冻结 245 条件中 206 个双指标齐全（222 CS / 220 RU，独立补判 2 份后 224 CS）；0.6.6 阶段补跑后 245/245 RU 与 233/245 严格 CS；两版 P0/P1 完成后 490/490 RU 与答卷全部齐备（自动复核 238/245 与 236/245 完整 CS）；课程裁决后 489/490 完整 CS（仅 0.6.6 `G2-W+` `062/RU-004` 未决）。Pi-Matched 49/49 RU 与答卷全部齐备（自动复核 47/49 完整 CS，课程裁决 48/49 完整 CS，仅 `068/RU-005` 未决）。
- **同题配对与重采样**：每个指标先按题取两组均有观测的交集，逐题相减后等权平均。95% 区间按配对题目有放回重采样 10,000 次，固定种子 `20261222`（未校正多重比较）。整题二元结果另在 Pi-Matched 对照中附双侧 McNemar 精确检验。
- **未决界限**：全体缺失/未决界限把未定单元分别取最不利与最有利值（0 或 1），固定 49 题计算，只反映未决评分的影响，不是统计置信区间。
- **核心局限**：旧题复用、模拟客户与裁判同模型、补跑条件与首次不完全一致、裁决为事后非盲 AI 辅助、单次交付且限于 49 道 Python Web 任务。

每个指标先按题取两组均有观测的交集，逐题相减后等权平均。95% 区间按配对题目重采样 10000 次。全体缺失界限把未观测分数分别取最不利与最有利值，固定 49 题。G2-W+ 对 G1 的 RU 界限为 +9.15 至 +29.56 个百分点，CS 为 −6.55 至 +22.02。跨版本固定四方共同题目再计算两次分差之差，详见[共同样本分析](sweclar.md#066-跨版本复核)。见题复用、模型随机性与服务时段差异仍然存在。
