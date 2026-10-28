"""Shared test helpers (importable because conftest puts tests/ on sys.path via rootdir)."""
import json

from agents.tool_context import ToolContext


async def invoke_tool(tool, state, **args):
    """Calls an @function_tool the way the agent runtime does (JSON args in,
    string out), with `state` as the run context."""
    payload = json.dumps(args)
    ctx = ToolContext(context=state, tool_name=tool.name, tool_call_id="test-call", tool_arguments=payload)
    return await tool.on_invoke_tool(ctx, payload)
