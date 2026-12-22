# TribunalGraph · 对抗式决策法庭与红蓝推演多智能体引擎

TribunalGraph 用 LangGraph 编排决策推演。输入一个问题、候选方案和硬约束，系统收集证据，核验关键声明，并给出裁决和可能改变结论的条件。内置案例覆盖求职、项目立项和毕业课题选择。

**课程验收建议**　安装依赖后先运行 `python scripts/run_eval_cases.py --mode offline`，打开 [离线报告](data/eval_reports/eval_summary_offline.md)，对照 [智剪计划书](data/corpus/02_ai_agent_startup_prd.md) 检查四项任务的预算与工期。随后可启动 Web 查看事件流。有模型密钥时，再用同一案例做真实联调。

## 核心机理

1. **认识论上下文隔离**。正方论证收益，红队倒推失败路径，审计员核对资源上限。三方在独立的 ReAct 子图中工作，首轮只共享案情，不读取对方的推理历史。Supervisor 用 `asyncio.Semaphore` 限流，用 `gather(..., return_exceptions=True)` 隔离角色异常，并保留已取得的证据。
2. **跨轮交叉质证**。Supervisor 比较三方压缩笔记。发现可能改变结论的分歧且轮次允许时，将具体质疑和被质疑方自己的首轮笔记交还该角色。回应随原始证据进入核验。轮次上限为 1 时跳过此步。
3. **MCP 定量审计与 Citation Verifier**。审计员通过 stdio 调用计算工具。Verifier 逐项核对声明，程序将未匹配本轮证据的已核验引用降为未核验，并重新计数。Judge 根据核验结果给出裁决、来源与翻转条件。引用匹配只能证明来源存在，输入假设、资料真实性和结论仍需人工复核。

## 系统架构

```mermaid
flowchart TD
    S([开始]) --> Scope[Scope 立案与澄清]
    Scope -->|信息不足| Ask([返回追问，等待补充])
    Scope -->|信息充足| Router[Router 成本路由]
    Router -->|simple| Quick[Quick Advisor 单兵取证]
    Router -->|deep| Dispatch[Supervisor 首轮并行派发]
    Dispatch --> Advocate[正方 Advocate]
    Dispatch --> Red[红队 Red Team]
    Dispatch --> Audit[审计员 Auditor]
    Advocate --> Review{Supervisor 复核分歧}
    Red --> Review
    Audit --> Review
    Review -->|有分歧且轮次允许| Cross[Cross-Exam 定向质证]
    Review -->|证据充分或达到上限| Verify[Citation Verifier 引证核验]
    Cross --> Verify
    Quick --> Verify
    Verify --> Judge[Judge 裁决与翻转条件]
    Judge --> Done([结束])
```

`auto` 由 Router 选择路径，显式指定 `simple` 或 `deep` 时按请求执行。两条路径都经过 Verifier 和 Judge。接口、事件及字段见 [ARCHITECTURE.md](ARCHITECTURE.md)，前端规范见 [DESIGN_SPEC.md](DESIGN_SPEC.md)。

| 目录 | 内容 |
| --- | --- |
| `src/tribunal_graph/agents/`、`llm/` | 状态图、角色、工具授权、结构化输出与重试 |
| `src/tribunal_graph/rag/`、`mcp_server/`、`tools/` | 检索、定量工具、公共资料查询与反思工具 |
| `data/corpus/`、`skills/` | Markdown 私有档案样本、角色规范 |
| `src/tribunal_graph/server/`、`web/` | FastAPI、SSE、历史与导出、原生 HTML/CSS/JS |
| `scripts/`、`tests/` | 真实推演 CLI、批量验收与离线测试 |

## 核心能力

- **本地混合 RAG** 按标题和段落切分 Markdown，也读取 TXT。BM25 与字符 n-gram TF-IDF 余弦相似度分别排序，再用 RRF（k=60）融合。默认不下载模型。片段保留文档、章节与 `chunk_id`，上传后重建索引。
- **自研 stdio MCP** 由当前 Python 解释器启动，无需另开服务。四类工具分别负责加权矩阵 `weighted_decision_matrix`、固定种子的敏感性分析 `monte_carlo_sensitivity`、串行预算工期审计 `timeline_budget_audit` 和 SQLite 裁决台账。台账分为 `record_verdict_ledger` 和 `query_verdict_ledger` 两个接口，因此工具发现会列出 5 个名称。
- **四个热加载 Agent Skills** 每次推演按所选 ID 读取 `skills/*/SKILL.md`，依照 `target_roles` 注入角色提示词。`premortem-redteam` 约束红队，`evidence-triangulation` 规范取证，`quantitative-rigor` 指导审计，`verdict-precision` 约束裁决。
- **零构建前端** 支持日夜双主题。SSE 驱动实时有向图，点击节点可在抽屉中查看事件、工具返回与证据。支持停止运行、回看历史和导出 Markdown。

## 快速开始

在项目根目录运行命令。支持 Python 3.11–3.13，推荐 3.12。首次安装依赖需要访问软件包源。

### 1. 创建虚拟环境

Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

若 PowerShell 限制脚本激活，可用 `.\.venv\Scripts\python.exe` 代替下文的 `python`，用同一解释器加 `-m uvicorn` 启动服务。

macOS / Linux

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

### 2. 选择运行方式

| 方式 | 模型与工具 | 适用场景 |
| --- | --- | --- |
| Web 演示回放模式 | 固定智剪事件流，无需密钥 | 浏览图、抽屉和裁决展示 |
| offline 离线回归 | FakeLLM + 真实本地 RAG、stdio MCP、Skills，关闭公网检索 | 确定性检查程序路径与工具凭证 |
| live、CLI、Web 真实推演 | OpenAI 兼容模型，按角色和开关提供工具 | 验证真实推理、服务连接和消耗 |

**无 Key** 可直接跳到下一步。真实推演需要在项目根目录创建 `.env`。PowerShell 可用以下命令保留已有配置，macOS / Linux 可用 `cp -n .env.example .env`。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

将模板中 `LLM_API_KEY` 的占位符换成有效密钥。也可直接设置环境变量。默认地址为 `https://api.deepseek.com/v1`，`LLM_MODEL=deepseek-chat`。使用其他兼容服务时同步设置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_FAST_MODEL`，快模型留空则复用主模型。默认 `LLM_STRUCTURED_MODE=auto`，优先函数调用，失败后回退 JSON 解析并重试。

可选配置 `TAVILY_API_KEY`，留空时仍可尝试免密钥公开检索。真实推演可能产生费用并向模型服务发送问题和检索片段。`--no-web` 只关闭公网检索，仍需连接模型服务。请使用获准发送的材料，勿提交密钥或含私有内容的报告。

### 3. 启动 Web

```bash
uvicorn tribunal_graph.server.main:app --reload
```

打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)。无 Key 时点击“体验演示回放”，确认页面出现“演示回放模式”再启动。可在 [健康检查](http://127.0.0.1:8000/api/health) 查看模型配置标记、语料数、MCP 与 Skills。配置标记仅说明检测到密钥，实际可用性需用真实请求验证。

### 4. 运行 CLI 和评测

在已激活虚拟环境的终端运行。CLI 只做真实推演，`--case` 的 1、2、3 分别对应求职、智剪、毕业课题。若收到追问，保留原问题并用 `--clarification` 补充约束。

```bash
python scripts/run_cli.py --case 2 --mode deep
python scripts/run_cli.py --question "智剪计划书的付费转化率假设是多少？" --mode simple --no-web
```

批量评测默认运行全部四例。可用空格分隔多个 ID，并用 `--output` 指定报告路径。

```bash
python scripts/run_eval_cases.py --mode offline
python scripts/run_eval_cases.py --mode offline --cases case1_offer_deep case4_quick_simple --output data/eval_reports/subset.md
python scripts/run_eval_cases.py --mode live --cases case2_startup_deep --no-web
python scripts/run_eval_cases.py --mode live
```

| 用例 ID | 路径 | 复核重点 |
| --- | --- | --- |
| `case1_offer_deep` | deep | Offer 档案，按储蓄与工时达标分做加权比较 |
| `case2_startup_deep` | deep | 四项任务串行合计 42,000 元、22 周，对照 35,000 元、16 周上限 |
| `case3_research_deep` | deep | 毕业课题备忘录，核查是否触发质证并收到回应 |
| `case4_quick_simple` | simple | 区分月营收与毛利润，检查单兵取证、核验与裁决 |

默认报告为 `data/eval_reports/eval_summary_<mode>.md`，同模式重跑会覆盖。耗时包含每例的 MCP 启动与关闭，总耗时还包含建索引。RAG / MCP 按图返回的证据条目计数，重复命中也计入，台账写入不计作证据。核验分母是 Verifier 实际检查的声明数。离线模型按预设输入发起工具调用，检查指定原文和计算凭证，裁决及翻转条件为预设文本，Token 为零。

完成闭环且满足用例检查时标为“通过”。有隔离错误或缺少预期证据、路径时标为“降级”。异常中止、等待澄清或缺少核验与裁决时标为“失败”，其余用例继续。存在失败时返回 1，成功或仅降级返回 0，live 缺密钥返回 2。评测使用临时台账。普通推演默认台账为 `data/verdict_ledger.db`，Web 历史为 `data/run_history.json`。

## 测试与验证边界

```bash
python -m pytest -q
```

离线套件覆盖本地检索、MCP 计算与台账、Skills 加载、澄清和路由、并发与异常隔离、质证与引用核验、服务接口和评测报告。测试使用 FakeLLM 或测试桩控制外部依赖，部分测试会启动真实 MCP 子进程。无需模型密钥或公网。

离线通过不能验证模型判断、兼容接口的工具调用能力、实时网页可用性与实际 Token 费用。真实联调需具备有效密钥、可访问的模型端点和对应模型权限。打开公网检索时还需外网可达。建议对照报告中的路由、引用、核验数与隔离错误逐项检查，尤其留意模型是否实际请求了所需工具。
