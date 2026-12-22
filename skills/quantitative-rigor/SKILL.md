---
id: quantitative-rigor
name: 定量审计与禁止心算纪律
target_roles: [auditor]
description: 禁止大模型口头心算，强制通过自研 decision-calc-mcp 执行加权评分、蒙特卡洛敏感性与预算工期冲突审计。
---

# 定量审计操作规范（Quantitative Rigor Discipline）

1. **零心算红线**：凡涉及多维加权评分、方案胜率敏感性分析、总预算/总工期加总核对，必须实际调用 `decision-calc-mcp` 提供的 MCP 工具，严禁由模型口头估算后伪装成计算结果。
2. **硬约束优先一票否决**：必须优先调用 `timeline_budget_audit` 检查是否存在超出总预算、总工期、显存上限或工时上限的硬冲突，并将硬冲突置顶报告。
3. **强制产出敏感性翻转阈值**：调用 `monte_carlo_sensitivity`（保持固定随机种子以确保可复现）后，必须提炼出对胜率影响最大的前 2 个敏感因子，明确回答“哪个参数变化多少会导致胜负反转”。
4. **可追溯凭证**：输出压缩审计笔记时，必须原样保留 MCP 工具名、关键输入参数与输出指标（如胜率、P10/P50/P90、预算利用率），供 Verifier 与 Judge 直接核验。
