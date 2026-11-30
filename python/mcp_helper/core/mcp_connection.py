"""MCP stdio connection lifecycle with bounded initialization timeouts."""
from __future__ import annotations

from typing import Any, Callable


async def connect_server(
    server_name: str,
    params: Any,
    *,
    asyncio: Any,
    exit_stack_factory: Callable[[], Any],
    client_session_factory: Callable[..., Any],
    stdio_client: Callable[..., Any],
):
    """Initialize one MCP server and close its resources if setup fails."""
    server_stack = exit_stack_factory()
    await server_stack.__aenter__()
    try:
        async with asyncio.timeout(10):
            read, write = await server_stack.enter_async_context(stdio_client(params))
        async with asyncio.timeout(10):
            session = await server_stack.enter_async_context(client_session_factory(read, write))
        async with asyncio.timeout(10):
            await session.initialize()
        async with asyncio.timeout(10):
            listed = await session.list_tools()
        return server_name, server_stack, session, listed
    except BaseException:
        await server_stack.aclose()
        raise
