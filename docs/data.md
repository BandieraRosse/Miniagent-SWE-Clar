# 数据字典与分析口径

[首页](../README.md) · [实验协议](sweclar.md) · [复现](../REPRODUCIBILITY.md)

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

## 新版报告字段

- `stage / protocol / seed / tasks` 记录批次、协议、种子与题目。调度顺序见[生成器](../experiments/replication.py)，种子 20261222，按子集轮转组别、再混排题目。同题条件串行。
- `provenance` 保存核心提交与实验提交、清单及请求指纹。`rows` 每行用 `task + group` 定位。`input / settings` 用于核对输入、配置的一致性。
- `scores / cs` 表示各需求项的语义判分和题内平均。独立请求只看测验及其评分材料，冲突或缺项按协议记缺失。`ru_passed / ru_count` 是通过数和总需求数，`ru` 为题内比例，`resolved` 表示整题通过。IS 统计明确通过题数，缺失计未通过。
- `rounds / stop / question_chars / reply_chars` 记录获答轮次、终止与字符量。`multiple_eligible / policy_differences` 衡量多候选机会与改变模型首选的次数。字符数无法直接衡量真人作答时间。
- `usage / requests / attempts / judge_resumes / errors` 用于追查用量、请求、执行与补判。正式批记录 4819 次候选请求，不含客户、监督、评分及未落盘请求。不要据此推算完整账单。
- `dispatch / pacing` 描述调度与调速，`groups / contrasts / splits` 为分组、配对和分批汇总。内部 `null` 表示缺失，数值 0 表示实际零分。

## 统计与局限

245 个正式条件中，206 个双指标齐全，16 个仅有 CS，14 个仅有 RU，9 个都缺。首轮流程完整 179 个，续判 43 次补齐 28 份 CS。续判沿用原答卷。历史零输出补测 9 次单列，新版无符合条件者。

每个指标先按题取两组均有观测的交集，逐题相减后等权平均。95% 区间按配对题目重采样 10000 次。全体缺失界限把未观测分数分别取最不利与最有利值，固定 49 题。G2-W+ 对 G1 的 RU 界限为 +9.15 至 +29.56 个百分点，CS 为 −6.55 至 +22.02。跨版本固定四方共同题目再计算两次分差之差，详见[共同样本分析](sweclar.md#066-跨版本复核)。见题复用、模型随机性与服务时段差异仍然存在。
