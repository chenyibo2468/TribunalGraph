# TribunalGraph 评测报告

> **离线回归模式（FakeLLM + 真实 RAG/MCP/Skills）**

模式：offline · 日期：2026-12-22 · 模型：FakeLLM · 总耗时：4.61 s · 公网检索：关闭

离线裁决与翻转条件为预设文本。核验只检查原文片段与工具凭证，不评判推理质量。FakeLLM 不产生计费 Token。

## 汇总表

| 用例 ID | 请求 → 实际路由 | 状态 | 耗时(s) | Token 输入 / 输出 | RAG / MCP | 核验 verified / total_claims | 交叉质证 | 翻转条件数 | 隔离错误数 |
|---|---|---|---:|---:|---:|---:|---|---:|---:|
| case1_offer_deep | deep → deep | 通过 | 1.07 | 0 / 0 | 2 / 1 | 2 / 2 | 否 | 3 | 0 |
| case2_startup_deep | deep → deep | 通过 | 1.02 | 0 / 0 | 2 / 1 | 2 / 2 | 否 | 3 | 0 |
| case3_research_deep | deep → deep | 通过 | 0.92 | 0 / 0 | 3 / 0 | 1 / 1 | 是 | 3 | 0 |
| case4_quick_simple | simple → simple | 通过 | 1.11 | 0 / 0 | 1 / 0 | 1 / 1 | 否 | 1 | 0 |

## 分用例详单

### case1_offer_deep · 通过

查阅 Offer 档案，在两年储蓄至少18万元、周工时不超过52小时的约束下，北京大厂和杭州创业公司选哪家？用加权矩阵验算，储蓄和工时达标各占一半，达标10分，否则0分。

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（flip_conditions）：杭州周均超过52小时则暂停签约；两年储蓄低于18万元则重选；北京工时降至52小时以内则复评

**证据来源（前 5 条）**

1. RAG `doc01#c03` · 01_career_offer_comparison.md — - 薪酬结构：月薪 22,000 元 × 13 薪（年包 28.6 万元）+ 0.15% 期权（4 年归属，1 年悬崖期，当前估值 1.2 亿元）。 - 实际生活成本估算：杭州房租
2. RAG `doc01#c02` · 01_career_offer_comparison.md — - 薪酬结构：月薪 28,000 元 × 16 薪（年包 44.8 万元），签约签字费 2 万元，无股票。 - 实际生活成本估算：北京合租通勤房租约 4,800 元/月，日常消费约
3. MCP `weighted_decision_matrix` · 按非负权重汇总各方案 scores（维度名到 0–10 分的映射）。 — {"normalized_weights": {"储蓄": 0.5, "工时": 0.5}, "ranking": [{"name": "杭州", "score": 10.0, "contributions": {"储蓄": 5.0, "工时": 5.0}}, {"name": "北京", "score": 5.0, "contributions": {"储蓄": 5.0, "工时": 0.0}}], "margin": 5.0}

**最终裁决摘要**　离线预设裁决：按两项达标分优先考虑杭州，签约前确认发布期工时。

### case2_startup_deep · 通过

查阅智剪多智能体 SaaS 计划书，用 timeline_budget_audit 审计四项任务串行成本与工期。3人团队能否在35000元、16周内上线并获得500名付费用户？是否立项？

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（flip_conditions）：预算压至35000元以内再审；关键路径缩至16周以内再审；试点付费转化达到5%再评估增长假设

**证据来源（前 5 条）**

1. RAG `doc02#c02` · 02_ai_agent_startup_prd.md — 1. 假设产品上线后通过 B 站和小红书免费发帖自然裂变，第 1 个月即可获取 10,000 名注册用户，付费转化率达到 5%（即 500 付费用户，月营收 49,500 元）。 
2. RAG `doc02#c01` · 02_ai_agent_startup_prd.md — - 团队构成：3 名在校研究生（1 名算法/Agent、1 名全栈前端、1 名短视频运营），均可投入课余时间每周每人 18 小时。 - 可动用启动资金：总预算 35,000 元（来
3. MCP `timeline_budget_audit` · 核对串行任务的总预算与总周数，利用率 1 表示刚好用尽。 — {"total_budget": 42000.0, "total_weeks": 22.0, "is_feasible": false, "budget_utilization": 1.2, "week_utilization": 1.375, "conflicts": ["预算超限：42000 > 35000", "工期超限：22 > 16"]}

**最终裁决摘要**　离线预设裁决：暂缓原方案，先缩减范围并验证付费转化。

### case3_research_deep · 通过

查阅毕业课题备忘录，单卡24GB、经费3000元、36周送审，选微调70B还是轻量多智能体事实验证？请交叉质证算力可行性与论文创新性。

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（flip_conditions）：获得连续100小时的8卡资助则复评微调；API费用超过3000元则缩减实验；8周无基线则调整选题
- 质证回应：advocate：通过同样本消融检验增益，未获增益则撤回优势主张。

**证据来源（前 5 条）**

1. RAG `doc03#c03` · 03_cuc_grad_research_options.md — - 潜在亮点：聚焦推理期测试时计算（Test-Time Compute）与多智能体上下文隔离机制，在公开谣言基准数据集（如 PHEME / Weibo21 / MCFEND 抽样集
2. RAG `doc03#c02` · 03_cuc_grad_research_options.md — - 潜在亮点：题目听起来宏大前沿。 - 现实约束：单卡 24GB 无法全量微调 70B 模型，即便 QLoRA 4-bit 量化也会显存溢出；租用 8×A100 集群按 30 元/
3. RAG `doc03#c01` · 03_cuc_grad_research_options.md — - 距开题答辩剩余时间：8 周；距盲审送审剩余时间：36 周。 - 可用本地算力：单卡 RTX 4090（24GB 显存），无多机多卡 A100 集群；API 经费上限 3,000

**最终裁决摘要**　离线预设裁决：优先轻量框架，用同一批样本做消融对照。

### case4_quick_simple · 通过

只查智剪计划书，500名付费用户对应的月营收能否直接当成毛利润？

- 路由理由（route_reason）：用户手动指定模式
- 已加载 Skills：evidence-triangulation, premortem-redteam, quantitative-rigor, verdict-precision
- 翻转条件（flip_conditions）：若相关成本为0，两者金额才相同

**证据来源（前 5 条）**

1. RAG `doc02#c02` · 02_ai_agent_startup_prd.md — 1. 假设产品上线后通过 B 站和小红书免费发帖自然裂变，第 1 个月即可获取 10,000 名注册用户，付费转化率达到 5%（即 500 付费用户，月营收 49,500 元）。 

**最终裁决摘要**　离线预设裁决：不能直接等同，计算毛利润还需扣除相应成本。
