"""Run a live TribunalGraph case using the configured OpenAI-compatible endpoint."""

import argparse
import asyncio
import sys
from contextlib import AsyncExitStack

from tribunal_graph.config import ROOT, Settings

CASES = {
    "1": "请查阅应届硕士 Offer 私有档案，比较北京大厂和杭州创业公司。"
         "要求两年存下18万元、每周不超过52小时，并兼顾长期技术成长，应选哪份？",
    "2": "按智剪多智能体 SaaS 计划书，3人团队能否在35000元预算、16周内上线并获得500名付费用户？是否立项？",
    "3": "请查阅毕业课题备忘录，在单卡24GB、经费3000元、36周送审的约束下，"
         "如何在微调70B多模态模型与轻量级多智能体事实验证框架之间选择？",
}


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("必须是正整数")
    return number


def parse_args():
    parser = argparse.ArgumentParser(description="TribunalGraph 真实推演与裁决")
    questions = parser.add_mutually_exclusive_group(required=True)
    questions.add_argument("--question", help="自定义决策问题")
    questions.add_argument("--case", choices=CASES, help="1 求职，2 智剪立项，3 毕业课题")
    parser.add_argument("--clarification", help="补充约束，跳过再次追问")
    parser.add_argument("--mode", choices=["auto", "simple", "deep"], default="auto")
    parser.add_argument("--max-concurrent", type=positive, help="同时运行的角色上限")
    parser.add_argument("--max-rounds", type=positive, help="设为 1 时跳过交叉质证")
    parser.add_argument("--no-rag", action="store_true", help="关闭本地检索")
    parser.add_argument("--no-mcp", action="store_true", help="关闭定量工具与台账")
    parser.add_argument("--no-web", action="store_true", help="关闭公网检索")
    return parser.parse_args()


def show_event(event):
    print(f"[{event.seq:03d} {event.node}] {event.title}  {event.summary}", flush=True)


async def run(args, settings):
    from tribunal_graph.agents import TribunalRuntime, run_tribunal
    from tribunal_graph.llm.client import create_chat_model
    from tribunal_graph.mcp_server.client import DecisionCalcMCPClient
    from tribunal_graph.rag.hybrid_retriever import HybridRetriever
    from tribunal_graph.skills_loader.loader import SkillLoader

    loader = SkillLoader()
    async with AsyncExitStack() as stack:
        client = None
        if not args.no_mcp:
            try:
                client = await stack.enter_async_context(DecisionCalcMCPClient())
            except Exception as exc:
                print(f"MCP 启动失败，跳过定量工具与台账（{type(exc).__name__}）", file=sys.stderr)
        runtime = TribunalRuntime(
            settings=settings, model=create_chat_model(settings),
            fast_model=create_chat_model(settings, fast=True),
            structured_mode=settings.llm_structured_mode, mcp_client=client,
            retriever=None if args.no_rag else HybridRetriever(ROOT / "data" / "corpus"),
            skill_loader=loader, event_callback=show_event)
        result = await run_tribunal(
            args.question or CASES[args.case], runtime=runtime, pipeline_mode=args.mode,
            clarification_reply=args.clarification, enabled_skills=[s.id for s in loader.list_skills()],
            use_mcp=client is not None, use_rag=not args.no_rag, use_web=not args.no_web,
            max_concurrent=args.max_concurrent, max_rounds=args.max_rounds)
    if result["need_clarification"]:
        print(f"\n{result['clarification_question']}\n请保留原问题并用 --clarification 补充。")
    else:
        print("\n" + result["final_verdict"])


def main():
    args = parse_args()
    try:
        settings = Settings()
        if not settings.llm_api_key:
            print("请先在项目 .env 或环境变量中配置 LLM_API_KEY、DEEPSEEK_API_KEY "
                  "或 OPENAI_API_KEY，再启动推演。", file=sys.stderr)
            return 2
        asyncio.run(run(args, settings))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"推演未完成（{type(exc).__name__}），请检查模型配置与服务连接。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
