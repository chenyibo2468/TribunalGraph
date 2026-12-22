# TribunalGraph · 系统架构与接口契约（ARCHITECTURE.md）

> 版本：v1.0（总设计师定稿，Phase 1–3 唯一技术契约）

## 1. 项目定位与核心创新
**TribunalGraph** 是一个面向高风险个人/学术/商业决策的**对抗式多智能体推演与事实审计系统**。
相比传统单向“搜资料 → 拼报告”的 DeepResearch，本系统将多智能体核心机理升维为三点工程突破：
1. **认识论上下文隔离（Epistemic Context Isolation）**：正方辩手（Advocate）、红队破坏者（Red-Team Pre-mortem）与约束审计员（Constraint Auditor）在各自独立上下文的 ReAct 子图中并行取证，互不可见，防止大模型常见的“和稀泥/确认偏误”。
2. **跨轮交叉质证回路（Cross-Examination Loop）**：Supervisor 收集第一轮三方压缩证据后，抽取核心分歧点，定向发起第二轮交叉质证（将红队最致命质疑抛给正方回应，将正方最乐观假设抛给红队打假），并由真实 `asyncio.Semaphore` 控制并发上限。
3. **定量验算与可验证裁决（MCP Quantitative Audit + Citation Verifier）**：通过自研 stdio MCP Server（`decision-calc-mcp`）执行加权决策矩阵、确定性蒙特卡洛敏感性分析与时间/预算冲突审计，杜绝 LLM 心算编造数字；独立 Verifier 节点对所有声明做证据核验并发射 `claim_verified` 可观测事件，最终由 Judge 输出明确裁决与**结论翻转条件（Flip Conditions）**。

---

## 2. 权威目录结构

```text
TribunalGraph/
├── AGENTS.md
├── ARCHITECTURE.md
├── DESIGN_SPEC.md
├── README.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── data/
│   └── corpus/                          # 内置私有档案样本（本地混合 RAG 语料）
│       ├── 01_career_offer_comparison.md
│       ├── 02_ai_agent_startup_prd.md
│       └── 03_cuc_grad_research_options.md
├── skills/                              # 自定义 Agent Skills（热加载注入 Prompt）
│   ├── premortem-redteam/SKILL.md
│   ├── evidence-triangulation/SKILL.md
│   ├── quantitative-rigor/SKILL.md
│   └── verdict-precision/SKILL.md
├── src/
│   └── tribunal_graph/
│       ├── __init__.py
│       ├── config.py                    # 统一配置加载与环境变量校验
│       ├── schemas.py                   # 全局 Pydantic 模型（状态、路由、证据、裁决、SSE事件）
│       ├── llm/
│       │   ├── __init__.py
│       │   └── client.py                # OpenAI兼容/DeepSeek客户端 + invoke_structured 容错封装
│       ├── rag/
│       │   ├── __init__.py
│       │   ├── chunker.py               # Markdown 标题感知分块 + 元数据留痕
│       │   └── hybrid_retriever.py      # BM25 + 本地TF-IDF/API向量 + RRF(k=60) 混合检索
│       ├── mcp_server/
│       │   ├── __init__.py
│       │   ├── decision_calc_server.py  # 自研 FastMCP stdio Server（4个定量/台账工具）
│       │   └── client.py                # MCP stdio 客户端连接、工具发现与异步调用封装
│       ├── skills_loader/
│       │   ├── __init__.py
│       │   └── loader.py                # 扫描 skills/*/SKILL.md 解析元信息并按角色注入
│       ├── tools/
│       │   ├── __init__.py
│       │   ├── web_search.py            # 可插拔公网检索（Tavily优先 -> Wikipedia/arXiv/DDG降级）
│       │   └── think.py                 # 显式反思工具 think_tool
│       ├── agents/
│       │   ├── __init__.py
│       │   ├── prompts.py               # 各角色职责单一提示词模板
│       │   ├── state.py                 # LangGraph TypedDict 状态定义
│       │   ├── scope_router.py          # Scope 澄清节点 + Simple/Deep 成本路由节点
│       │   ├── specialist.py            # 通用单角色 ReAct 子图（Advocate/RedTeam/Auditor 复用）
│       │   ├── supervisor.py            # Supervisor 并行调度（Semaphore+容错隔离）+ 交叉质证
│       │   ├── verifier_judge.py        # Citation Verifier 核验节点 + Judge 终审裁决生成
│       │   └── graph.py                 # 总装 StateGraph（Simple / Deep / Auto 统一入口）
│       └── server/
│           ├── __init__.py
│           ├── events.py                # SSE 事件发射器与标准序列化
│           ├── demo_replay.py           # 明确标注的离线演示回放事件流（用于无 Key 界面预览）
│           ├── runner.py                # 编排执行器：加载Skills/RAG/MCP、转发SSE、支持中断停止与导出
│           └── main.py                  # FastAPI 应用（REST + SSE + 静态前端托管）
├── web/
│   ├── index.html                       # 单页高审美应用入口（或模块化原生 JS/CSS，零构建即可启动）
│   ├── styles/
│   │   ├── tokens.css                   # 85/10/5 日/夜双主题 Token 与字体排印
│   │   └── app.css                      # 建筑感编排沙盘、抽屉、微交互与圆形换肤样式
│   └── js/
│       ├── api.js                       # SSE 客户端、停止中断、文档上传、历史与导出
│       ├── graph-canvas.js              # SVG/Canvas 有向编排流图（动态脉冲、节点点击钻取）
│       ├── drawer.js                    # 节点流水线、原始事件报文、证据切片与缺省态艺术卡
│       └── app.js                       # 状态管理（Single Source of Truth）、微交互、圆形换肤
├── scripts/
│   ├── run_cli.py                       # 命令行运行与 Phase 2 联调脚本
│   └── run_eval_cases.py                # 自动化跑通 3+ 代表性验收测试用例并导出证据报告
├── tests/
│   ├── test_rag.py
│   ├── test_mcp.py
│   ├── test_skills.py
│   ├── test_graph_unit.py               # 使用 FakeLLM 离线测试 Simple/Deep/澄清/工具失败隔离
│   └── test_server_api.py               # FastAPI /api/health, /api/tribunal, /api/export 测试
└── docs/
    └── ai-interaction-logs/             # 分阶段真实 AI 交互记录
```

---

## 3. 核心模块契约

### 3.1 本地混合 RAG（`src/tribunal_graph/rag/`）
- **输入目录**：默认读取 `data/corpus/*.md` 与 `*.txt`，并支持运行时通过 API 上传新增文档并热更新索引。
- **分块策略**：按 Markdown 标题（`# / ## / ###`）+ 段落切分（单块目标 300–500 字符，重叠 60 字符），每块强制携带：`doc_id`、`title`、`section`、`chunk_id`、`source_path`、`content`。
- **混合检索**：
  - 词法路：BM25（中英文混合分词：优先 `jieba`，未安装则自动用中文单字/双字 + 英文正则分词）。
  - 语义路：优先支持可选 OpenAI 兼容 Embeddings API；默认无外网依赖模式采用 `scikit-learn`（或纯 `numpy`）字符 n-gram TF-IDF + Cosine 相似度。
  - 融合重排：**RRF（Reciprocal Rank Fusion, $k=60$）**，返回 Top-K（默认 5），每条结果包含 `chunk_id, title, section, bm25_score, vec_score, rrf_score, snippet`。
- **异常边界**：空查询或空语料库返回空列表并记录结构化 warning，绝不抛未捕获异常。

### 3.2 自研领域 MCP Server（`src/tribunal_graph/mcp_server/decision_calc_server.py`）
使用官方 `mcp` Python SDK（`FastMCP("decision-calc-mcp")`），通过 stdio 运行，暴露以下 **4 个核心工具**：
1. `weighted_decision_matrix(options: list[dict], criteria: list[dict]) -> dict`
   - 输入各方案在不同维度上的评分（0–10）与权重，返回归一化权重、各方案加权得分、维度贡献拆解、第一/第二名分差。
2. `monte_carlo_sensitivity(base_option_a: float, base_option_b: float, factors: list[dict], iterations: int = 2000, seed: int = 42) -> dict`
   - 对不确定因子（`name`, `impact_a_min`, `impact_a_max`, `impact_b_min`, `impact_b_max`）执行固定随机种子蒙特卡洛采样，返回：`option_a_win_rate`、`option_b_win_rate`、`delta_p10/p50/p90`、按敏感度排序的 `top_flip_factors`（结论翻转阈值说明）。
3. `timeline_budget_audit(tasks: list[dict], max_budget: float, max_weeks: float) -> dict`
   - 核查任务清单的预算总和、工期总和与硬性上限，返回 `is_feasible`、`budget_utilization`、`week_utilization`、`conflicts: list[str]`。
4. `record_verdict_ledger(case_id: str, question: str, verdict: str, confidence: float, flip_condition: str) -> dict` 与 `query_verdict_ledger(keyword: str = "", limit: int = 5) -> dict`
   - 将历史裁决写入本地 SQLite（`data/verdict_ledger.db`）并支持按关键词检索复用。

### 3.3 自定义 Agent Skills（`skills/*/SKILL.md`）
每个 `SKILL.md` 顶部包含 YAML Frontmatter：
```yaml
---
id: premortem-redteam
name: 红队事前验尸纪律
target_roles: [red_team]
description: 假设决策在一年后彻底失败，强制倒推致命前提与隐性成本
---
```
`SkillLoader` 扫描目录后返回元数据列表；运行时根据前端/CLI 勾选的 `skill_ids`，将正文注入对应角色的 System Prompt，并发射 `skill_loaded` 事件。

### 3.4 LangGraph 多智能体状态与执行流（`src/tribunal_graph/agents/`）
- **总状态 `TribunalState`**：
  - `question: str`（用户原始决策问题）
  - `clarification_reply: str | None`（第二轮补充约束）
  - `pipeline_mode: Literal["auto", "simple", "deep"]`
  - `resolved_mode: Literal["simple", "deep"]`
  - `route_reason: str` / `route_confidence: float`
  - `need_clarification: bool` / `clarification_question: str`
  - `case_brief: str`（Scope 生成的结构化案情简报）
  - `enabled_skills: list[str]` / `use_rag: bool` / `use_mcp: bool` / `use_web: bool`
  - `round_index: int` / `max_rounds: int`
  - `advocate_brief: str` / `red_team_brief: str` / `auditor_brief: str`
  - `cross_exam_notes: list[str]`（第二轮交叉质证回流记录）
  - `evidence_items: list[dict]`（所有结构化来源：URL / RAG chunk_id / MCP 计算凭证）
  - `verification_summary: dict`（Verifier 产出的 `total_claims`, `verified`, `disputed`, `unverified`, `checks`）
  - `final_verdict: str`（Markdown 最终裁决报告）
  - `flip_conditions: list[str]`（关键翻转条件列表）
  - `errors: list[dict]`（隔离捕获的子智能体/工具错误记录）
- **核心编排图拓扑**：
  ```text
  START -> scope_clarify
             ├─ need_clarification=True -> END (返回追问等待二轮补充)
             └─ need_clarification=False -> cost_router
                  ├─ resolved_mode=="simple" -> quick_advisor (单Agent ReAct) -> citation_verifier -> final_verdict -> END
                  └─ resolved_mode=="deep"   -> supervisor_round1 (Semaphore并行派发 Advocate + RedTeam + Auditor)
                                                  -> supervisor_review (识别核心分歧)
                                                  ├─ round < max_rounds 且存在关键分歧 -> cross_examination (Semaphore并行质证) -> citation_verifier
                                                  └─ 信息充分或达上限 -> citation_verifier -> final_verdict -> END
  ```

---

## 4. FastAPI REST 与 SSE 事件契约（`src/tribunal_graph/server/`）

### 4.1 REST 端点
- `GET /api/health` -> `{ status, llm_configured, llm_model, tavily_configured, rag_doc_count, rag_chunk_count, mcp_ready, skills: [...] }`
- `GET /api/corpus` -> 返回当前私有档案库文档列表与分块数
- `POST /api/corpus/upload` -> 上传 `.md/.txt` 文档写入 `data/corpus/` 并立即热重建混合 RAG 索引
- `POST /api/tribunal/stream` -> 接收 JSON 请求体：
  ```json
  {
    "question": "string",
    "clarification_reply": "string | null",
    "pipeline_mode": "auto | simple | deep",
    "demo_mode": false,
    "max_concurrent": 3,
    "max_rounds": 2,
    "use_rag": true,
    "use_mcp": true,
    "use_web": true,
    "enabled_skills": ["premortem-redteam", "evidence-triangulation", "quantitative-rigor", "verdict-precision"]
  }
  ```
  返回 `text/event-stream` SSE 流；前端中止连接或调用 `POST /api/tribunal/stop/{run_id}` 时后端取消 asyncio Task 并发送 `stopped` 事件。
- `GET /api/history` -> 返回最近运行历史摘要（存储在 `data/run_history.json`）
- `GET /api/history/{run_id}` -> 返回完整历史记录与事件日志
- `POST /api/export/{run_id}` -> 导出完整 Markdown 裁决报告（带 `Content-Disposition: attachment`）

### 4.2 标准 SSE 事件信封格式
每条 SSE 事件 `data:` 为 JSON 对象：
```json
{
  "run_id": "string",
  "seq": 1,
  "timestamp": "ISO8601",
  "type": "<event_type>",
  "node": "scope | router | supervisor | advocate | red_team | auditor | cross_exam | verifier | judge | system",
  "title": "简短中文展示标题",
  "summary": "一句人类可读摘要",
  "detail": {},
  "tokens": { "input": 0, "output": 0 }
}
```
权威 `<event_type>` 枚举：
- `session_started`
- `skill_loaded`（`detail`: `{skill_id, name, path, target_roles, content_preview}`）
- `tool_registered`（`detail`: `{source: "rag|mcp|web|builtin", tools: [{name, description}]}`）
- `scope_clarification`（`detail`: `{need_clarification, clarification_question, case_brief}`）
- `route_decision`（`detail`: `{requested_mode, resolved_mode, confidence, reason}`）
- `supervisor_dispatch`（`detail`: `{round, tasks: [{agent, focus}]}`）
- `agent_started` / `agent_thought` / `tool_start` / `tool_end` / `agent_compressed`
- `cross_exam_started`（`detail`: `{disputes: [{topic, attacker, defender, challenge}]}`）
- `claim_verified`（原创观测事件，`detail`: `{total_claims, verified, disputed, unverified, checks: [{claim, status, evidence_ref, note}]}`）
- `verdict_complete`（`detail`: `{verdict_markdown, flip_conditions, evidence_items, duration_sec, total_tokens}`）
- `warning` / `error` / `stopped`
