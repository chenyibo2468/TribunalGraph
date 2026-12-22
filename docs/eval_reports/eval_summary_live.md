# TribunalGraph 评测报告

> **真实模型模式（`deepseek-chat` + 真实 RAG/MCP/Skills，关闭公网检索）**

模式：live · 日期：2026-12-22 · 模型：deepseek-chat · 累计耗时：239.08 s（4 例分批执行合计） · 公网检索：关闭

本报告由 4 个单用例独立落盘的真实模型报告合并汇总（[case1](eval_live_case1_offer_deep.md) · [case2](eval_live_case2_startup_deep.md) · [case3](eval_live_case3_research_deep.md) · [case4](eval_live_smoke.md)），零额外 Token 消耗。

## 汇总表

| 用例 ID | 请求 → 实际路由 | 状态 | 耗时(s) | Token 输入 / 输出 | RAG / MCP | 核验 verified / total_claims | 交叉质证 | 翻转条件数 | 隔离错误数 |
|---|---|---|---:|---:|---:|---:|---|---:|---:|
| case1_offer_deep | deep → deep | 降级* | 70.79 | 140651 / 21637 | 99 / 1 | 10 / 15 | 是 | 8 | 0 |
| case2_startup_deep | deep → deep | 通过 | 62.85 | 160475 / 19814 | 128 / 1 | 10 / 17 | 是 | 6 | 0 |
| case3_research_deep | deep → deep | 通过 | 76.42 | 123266 / 18603 | 104 / 0 | 7 / 16 | 是 | 7 | 0 |
| case4_quick_simple | simple → simple | 通过 | 29.02 | 30873 / 5457 | 28 / 0 | 8 / 12 | 否 | 4 | 0 |
| **合计** | **4/4 路由一致** | **3 通过 / 1 降级** | **239.08** | **455265 / 65511** | **359 / 2** | **35 / 60** | **3/3 deep** | **25** | **0** |

> \* `case1_offer_deep` 标记为“降级”的原因是评测器未匹配到预期的 `weighted_decision_matrix` 工具凭证（正方说明其采用手工演算，而审计节点实际触发的 1 次 MCP 工具并非 `weighted_decision_matrix`）。其余所有维度（路由、语料命中、交叉质证、引证核验 10/15、8 条可量化翻转条件、零隔离错误）均正常运行。

## 分用例详单

### case1_offer_deep · 降级

查阅 Offer 档案，在两年储蓄至少18万元、周工时不超过52小时的约束下，北京大厂和杭州创业公司选哪家？用加权矩阵验算，储蓄和工时达标各占一半，达标10分，否则0分。

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 异常或缺口：缺少 `weighted_decision_matrix` 计算凭证
- 翻转条件（8 条）：含工时判定口径（逐周上限 vs 常态周）、杭州实际周均 >52h、两年现金储蓄 <18 万、不含公积金口径下调 ≥15%、B 轮融资未 close、北京连续 8 周 <52h、付费客户 6 个月无新增等阈值。
- 质证摘要：正方坚持杭州创业公司（B=10 vs A=5）；红队围绕二值计分同分失效与口径缺口做事前验尸。
- **最终裁决摘要**：条件性推荐 B（杭州创业公司），置信度 62%。A 储蓄达标（36–40 万）但周均 56–60h 越线；B 现金储蓄 22–26 万、周均约 50h，余量较薄。

### case2_startup_deep · 通过

查阅智剪多智能体 SaaS 计划书，用 `timeline_budget_audit` 审计四项任务串行成本与工期。3人团队能否在35000元、16周内上线并获得500名付费用户？是否立项？

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（6 条）：含并行化重跑 `total_weeks ≤ 16 && total_budget ≤ 35,000`、单条成本 ≤1.0 元、CAC ≤30 元、备案周期 ≤2 周、追加 ≥7,000 元且延期 ≥6 周等。
- 质证亮点：正方经第二轮质证**主动撤回**首轮“11 周入 16 周”的不严谨结论；审计员维持硬约束一票否决。
- **最终裁决摘要**：D) 不立项（原方案口径），置信度 82%。MCP `timeline_budget_audit` 实测 `total_budget=42000.0`、`total_weeks=22.0`、`is_feasible=false`、`budget_utilization=1.2`、`week_utilization=1.375`。

### case3_research_deep · 通过

查阅毕业课题备忘录，单卡24GB、经费3000元、36周送审，选微调70B还是轻量多智能体事实验证？请交叉质证算力可行性与论文创新性。

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（7 条）：含 20–30 条样本压测外推总 API 费 >1,500 元 / >3,000 元、外部算力资助 ≥24,000 元、24GB CPU offload 实测可行、300 条样本统计功效不足、与强基线差异 <2 个百分点、第 8 周基线缺失等。
- 质证亮点：正方经第二轮质证将“A 已被一票否决”修正为“A 在已证实约束下不可行、在未排除分支下条件性不可行”。
- **最终裁决摘要**：推荐选项 B（轻量多智能体对抗式事实验证），置信度 72%，以开题前四项前置验证为生效条件。

### case4_quick_simple · 通过

只查智剪计划书，500名付费用户对应的月营收能否直接当成毛利润？

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（4 条）：含作者澄清含税净额与综合成本 ≤1.0 元/条、实测成本落入 2.5–5.0 元/条区间、人力/分成/退款/合规成本占订阅价 >30%、未披露口径属硬缺陷。
- **最终裁决摘要**：不能将 49,500 元直接当作毛利润使用，置信度 88%。成功抓出计划书内部 **0.6 元/条（87.8% 毛利率）** 与 **2.5–5.0 元/条** 的口径冲突。

## 联调修复记录

- 首轮 `live` 联调时，3 个 `deep` 用例均在 `ScopeRouter` 触发 `need_clarification=True`（因提示词未声明本地语料库已接入）。
- 修复：`src/tribunal_graph/agents/prompts.py` 的 `SCOPE_SYSTEM_PROMPT` 补充说明“提及档案/计划书/备忘录等内部材料时，假设本地语料库已接入并由后续节点检索，不要仅因未粘贴原文就追问”。
- 回归验证：`pytest tests/test_graph_unit.py -q` → `19 passed in 4.48s`。
