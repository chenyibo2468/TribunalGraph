import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack

from langchain_core.tools import StructuredTool
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class DecisionCalcMCPClient:
    def __init__(self, timeout: float = 30):
        self.timeout = timeout
        self._stack = AsyncExitStack()
        self._session = None

    async def __aenter__(self):
        if self._session is not None:
            raise RuntimeError("MCP client already open")
        env = {"PYTHONUTF8": "1"}
        if os.getenv("VERDICT_LEDGER_DB"):
            env["VERDICT_LEDGER_DB"] = os.environ["VERDICT_LEDGER_DB"]
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "tribunal_graph.mcp_server.decision_calc_server"],
            env=env,
        )
        try:
            # Enter and unwind AnyIO task groups in the same task.
            async with asyncio.timeout(self.timeout):
                streams = await self._stack.enter_async_context(stdio_client(params))
                session = await self._stack.enter_async_context(ClientSession(*streams))
                await session.initialize()
                self._session = session
            return self
        except BaseException:
            await self._stack.aclose()
            raise

    async def __aexit__(self, *exc):
        self._session = None
        await self._stack.aclose()

    @property
    def session(self):
        if self._session is None:
            raise RuntimeError("Use async with DecisionCalcMCPClient()")
        return self._session

    async def list_tools(self):
        async with asyncio.timeout(self.timeout):
            return (await self.session.list_tools()).tools

    async def call_tool(self, name, arguments):
        async with asyncio.timeout(self.timeout):
            result = await self.session.call_tool(name, arguments)
        text = "\n".join(c.text for c in result.content if c.type == "text")
        if result.isError:
            raise ValueError(f"{name}: {text}")
        data = getattr(result, "structuredContent", None)
        return data if data is not None else json.loads(text)

    async def to_langchain_tools(self):
        def convert(tool):
            async def run(**kwargs):
                return await self.call_tool(tool.name, kwargs)

            return StructuredTool.from_function(
                coroutine=run, name=tool.name, description=tool.description or tool.name,
                args_schema=tool.inputSchema,
            )

        return [convert(t) for t in await self.list_tools()]
