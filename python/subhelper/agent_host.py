"""
The process that talks to your model. It receives the user's text from the browser, runs the model
(which calls `ui_send` / your tracked tools through MCP), and guarantees done:true at the end.

This demo has NO model: `handler` just sends frames, so you can test gateway + UI end to end.
Replace the body of `handler` with your real model loop.
"""
import asyncio
import logging

from hina_ui import get_bridge

logging.basicConfig(level=logging.INFO)
bridge = get_bridge()


async def handler(user_text: str) -> None:
    await bridge.emit(status="Planning…", icon="Brain")
    await asyncio.sleep(0.8)

    await bridge.emit(tool={"id": "t1", "name": "run_command", "state": "running",
                            "args": {"command": "npx create-next-app@latest my-app"}})
    await asyncio.sleep(2)
    await bridge.emit(tool={"id": "t1", "state": "ok", "summary": "app created"})

    await bridge.emit(
        text=f"You said **{user_text}**. ==Everything works.==\n\n* star list\n* second point\n",
        table={"title": "Demo", "columns": ["Step", "State"], "rows": [["create", "ok"], ["install", "ok"]]},
        links=[{"url": "https://nextjs.org/docs", "title": "Next.js docs", "description": "Routing and rendering"}],
    )
    # no done here: bridge.serve() sends done:true when the handler returns.
    # (With a real model, the model's last ui_send(done=True) does it; serve() is the safety net.)


if __name__ == "__main__":
    asyncio.run(bridge.serve(handler))
