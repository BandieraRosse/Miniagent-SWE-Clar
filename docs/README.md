# 实验文档入口

[首页](../README.md) · [复现指南](../REPRODUCIBILITY.md) · [数据字典](data.md)

建议先用离线脚本核对结果，再按问题阅读。

|问题|材料|
|---|---|
|各策略如何选择问题？|[澄清设计](clarification.md)、[实验提示](../miniagent/clarification/prompts.py)、[控制器](../miniagent/clarification/controller.py)|
|每轮怎样执行、失败如何处理？|[完整协议与记录](sweclar.md)、[两版补跑与盲复核协议](../experiments/legacy-protocol.md)、[终端用法](usage.md)、[文件权限](tools.md)|
|如何理解第一轮负结果？|[首轮备忘](sweclar-round-1.md)、[30 题对照](../experiments/results/explorer.html)、[动态验证](../experiments/results/dynamic-v4.html)|
|主流程优先在两版上有多大变化？|[0.5.3 首次](../experiments/results/workflow-v5.html)、[0.6.6 首次与跨版本](../experiments/results/refresh-066.html)、[0.6.6 补跑全覆盖](../experiments/results/recovery-066.html)、[两版裁决记录](sweclar-adjudication.md)|
|与外部基线 Pi 相比如何？|[Pi-Matched 评测与复现](pi-matched.md)、[交互式对照页](../experiments/results/pi-matched/results.html)、[设计对照](../experiments/results/pi-matched/Pi与MiniAgent设计对照.md)、[自动判分记录](../experiments/results/pi-matched/判分记录.md)、[课程裁决结论](../experiments/results/pi-matched/课程裁决/判分结论.md)|
|如何展示或核查实验？|[汇报与问答](sweclar-briefing.md)、[复现指南](../REPRODUCIBILITY.md)、[跨版本分析](../experiments/replication_compare.py)、[补跑复算](../experiments/recovery_report.py)、[两版复核复算](../experiments/legacy_report.py)、[裁决复算](../experiments/adjudicated_report.py)|

历史备忘中的本机临时目录、私有运行结果与课件仅说明当时的操作。离线入口以本仓库的 README 和复现指南为准。
