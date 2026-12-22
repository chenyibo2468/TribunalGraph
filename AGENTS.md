# TribunalGraph · 工程协作铁律（AGENTS.md）

本项目为课程结课综合项目：**TribunalGraph · 对抗式决策法庭与红蓝推演多智能体引擎**。
由总设计师统筹架构契约与验收，分阶段交由 Codex 实现子模块。所有编码必须严格遵循以下铁律：

## 1. 权威契约（单一事实源）
- 系统架构、目录结构、状态字段、工具契约与 SSE 事件协议以 [ARCHITECTURE.md](./ARCHITECTURE.md) 为唯一权威。
- 前端视觉色彩、排版、动效与交互红线以 [DESIGN_SPEC.md](./DESIGN_SPEC.md) 为唯一权威。
- **严禁擅自修改 SSE 事件名、字段名或 REST API 路径**；若确实需要扩展字段，必须保持向后兼容并同步更新 `ARCHITECTURE.md`。

## 2. 运行环境与跨平台兼容
- 目标运行环境：Windows 11 + Python 3.12（同时兼容 Python 3.11–3.13 及 macOS/Linux）。
- 严禁使用仅 Linux 可用的日期格式（如 `%-d`），日期格式化统一使用 `f"{dt.year}-{dt.month:02d}-{dt.day:02d}"`。
- 严禁依赖需要本地编译 C++ 或下载 GB 级模型权重的重型包（如 `torch` / `sentence-transformers`）；本地 RAG 必须纯轻量依赖、零下载秒跑。
- MCP Server 采用官方 `mcp` Python SDK 通过 `sys.executable -m tribunal_graph.mcp_server.decision_calc_server` 以 stdio 模式启动，不强依赖 Node/npx。

## 3. DeepSeek / OpenAI 兼容模型纪律
- 默认模型接口为 OpenAI 兼容协议（DeepSeek `https://api.deepseek.com/v1`，模型 `deepseek-chat`）。
- 所有结构化输出必须通过 `src/tribunal_graph/llm/client.py` 中的 `invoke_structured()` 统一封装，具备 `function_calling` 优先 + JSON 解析回退 + 自动重试机制，绝不裸调不带兜底的 `with_structured_output()`。
- **严禁硬编码任何真实 API Key**；只通过 `.env` / 环境变量读取。

## 4. 真实运行与测试红线
- 单元测试（`pytest`）必须可在无 API Key 的离线环境下 100% 通过（通过依赖注入 Fake LLM / 测试桩实现确定性测试）。
- 业务主链路在真实模式下必须真实调用 LLM、本地 RAG、自研 MCP Server 与公开检索，**严禁伪造工具返回或假造运行数据**（前端演示模式必须显式标注“演示回放模式”，与真实模式严格隔离）。
- 并发调度必须使用真实 `asyncio.Semaphore` + `asyncio.gather(..., return_exceptions=True)`，单个子智能体或工具失败必须留下结构化异常记录并优雅降级，不得导致整个图崩溃。

## 5. 最小改动与验证汇报
- 每个阶段只修改该阶段职责范围内的文件，不得破坏前一阶段已通过的测试。
- 完成代码编写后，必须运行对应阶段的 `pytest` 与语法/导入校验，汇报改动文件清单与实际运行结果。
