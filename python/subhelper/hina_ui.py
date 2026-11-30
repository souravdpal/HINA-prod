"""
hina_ui: one-file bridge from your Python agent / MCP server to the chat frontend.

    pip install websockets            (and `mcp` or `fastmcp` if you register the tool)

What you get
  * `ui_send` MCP tool   - the model fills ONE json with any of the fields below, empty ones are ignored
  * `@track` decorator   - wrap any real tool and its tool card (running -> ok/error) is sent automatically
  * `bridge.serve(fn)`   - receive user messages and optional music-control events
  * `bridge.emit(...)`   - send a frame yourself from plain Python

Frame sent to the browser (all fields optional, empty = ignored):
  {"status":"", "icon":"", "tool":{"id","name","state","args","summary","output"}, "text":"",
   "table":{"title","columns","rows"}, "images":[{"url","alt","caption"}], "links":[{"url","title","description"}],
   "artifact":{"id","title","kind","language","content"}, "error":"", "done":false}
Only `"done": true` ends a turn in the UI.
"""
import asyncio
from contextvars import ContextVar
import functools
import inspect
import json
import logging
import os
import time
import uuid
from collections import deque
from typing import Any, AsyncIterator, Awaitable, Callable, Optional
from urllib.parse import quote

try:  # pydantic ships with mcp/fastmcp; the fallback only keeps this file importable without them
    from pydantic import BaseModel
except ImportError:  # pragma: no cover
    BaseModel = object  # type: ignore

log = logging.getLogger("hina_ui")

DEFAULT_URL = os.environ.get("HINA_UI_WS", "ws://127.0.0.1:8787/agent")
DEFAULT_TOKEN = os.environ.get("HINA_UI_TOKEN", "")

# --------------------------------------------------------------------------------------
# 1. The frame the model fills in
# --------------------------------------------------------------------------------------


class ToolInfo(BaseModel):
    id: str = ""          # same id on "running" and on the later "ok"/"error" frame
    name: str = ""        # key into `tools` in model.config.ts (label + icon)
    state: str = ""       # "running" (default) | "ok" | "error"
    args: Any = None      # shown when the card is expanded
    summary: str = ""     # short result line on the card
    output: Any = None    # full output, shown when expanded
    model_config = {"extra": "ignore"}


class TableInfo(BaseModel):
    title: str = ""
    columns: list[str] = []
    rows: list[list[Any]] = []
    model_config = {"extra": "ignore"}


class ImageInfo(BaseModel):
    url: str = ""
    alt: str = ""
    caption: str = ""
    model_config = {"extra": "ignore"}


class LinkInfo(BaseModel):
    url: str = ""
    title: str = ""
    description: str = ""
    model_config = {"extra": "ignore"}


class ArtifactInfo(BaseModel):
    id: str = ""          # reuse the same id to update it while streaming
    title: str = ""
    kind: str = ""        # "html" (live preview) | "code" | "markdown"
    language: str = ""
    content: str = ""
    model_config = {"extra": "ignore"}


def _d(x: Any) -> dict:
    if x is None:
        return {}
    if hasattr(x, "model_dump"):
        return x.model_dump()
    return x if isinstance(x, dict) else {}


def _s(v: Any) -> str:
    return v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


_STATE_ALIASES = {
    "done": "ok", "success": "ok", "succeeded": "ok", "completed": "ok", "complete": "ok", "finished": "ok",
    "failed": "error", "fail": "error", "failure": "error", "start": "running", "started": "running",
    "in_progress": "running", "pending": "running",
}


def build_frame(
    *, status: str = "", icon: str = "", tool: Any = None, text: str = "", table: Any = None,
    images: Any = None, links: Any = None, artifact: Any = None, error: str = "", done: bool = False,
) -> dict:
    """Drop everything empty, normalise sloppy model input. Returns {} if there is nothing to show."""
    f: dict = {}

    if _s(status):
        f["status"] = _s(status)
        if _s(icon):
            f["icon"] = _s(icon)

    t = _d(tool)
    name = _s(t.get("name"))
    tid = _s(t.get("id")) or name
    if name or tid:
        state = _s(t.get("state")).lower()
        state = state if state in ("running", "ok", "error") else _STATE_ALIASES.get(state, "running")
        out: dict = {"id": tid, "name": name, "state": state}
        args = t.get("args")
        if isinstance(args, str) and args.strip():
            try:
                args = json.loads(args)
            except Exception:
                args = {"value": args}
        if args:
            out["args"] = _json_safe(args)
        if _s(t.get("summary")):
            out["summary"] = _s(t["summary"])
        if t.get("output") not in (None, "", [], {}):
            out["output"] = _json_safe(t["output"], 4000)
        f["tool"] = out

    if isinstance(text, str) and text != "":
        f["text"] = text

    tb = _d(table)
    cols = [str(c) for c in (tb.get("columns") or [])]
    if cols:
        f["table"] = {
            "title": _s(tb.get("title")),
            "columns": cols,
            "rows": [list(r) for r in (tb.get("rows") or []) if isinstance(r, (list, tuple))],
        }

    imgs = [{k: _s(v) for k, v in _d(i).items() if _s(v)} for i in (images or [])]
    imgs = [i for i in imgs if i.get("url")]
    if imgs:
        f["images"] = imgs

    lks = [{k: _s(v) for k, v in _d(i).items() if _s(v)} for i in (links or [])]
    lks = [i for i in lks if i.get("url")]
    if lks:
        f["links"] = lks

    a = _d(artifact)
    if isinstance(a.get("content"), str) and a["content"] != "":
        kind = _s(a.get("kind")).lower()
        f["artifact"] = {
            "id": _s(a.get("id")) or "artifact",
            "title": _s(a.get("title")) or "Untitled",
            "kind": kind if kind in ("html", "code", "markdown") else "code",
            "language": _s(a.get("language")),
            "content": a["content"],
        }

    if _s(error):
        f["error"] = _s(error)
    if done is True:
        f["done"] = True
    return f


def _json_safe(v: Any, limit: int = 600) -> Any:
    """JSON round-trip with a size cap so a huge tool result can't flood the socket."""
    try:
        s = json.dumps(v, default=str, ensure_ascii=False)
    except Exception:
        s = json.dumps(str(v), ensure_ascii=False)
    if len(s) > limit * 2 and isinstance(v, str):
        return v[:limit] + " …"
    if len(s) > limit * 8:
        return s[: limit * 8] + " …"
    return json.loads(s)


# --------------------------------------------------------------------------------------
# 2. The connection to the gateway
# --------------------------------------------------------------------------------------


class UIBridge:
    """Keeps one reconnecting websocket to gateway.mjs. Frames sent while offline are buffered in order."""

    def __init__(self, url: str = DEFAULT_URL, token: str = DEFAULT_TOKEN, max_buffer: int = 500):
        if token and "token=" not in url:
            url += ("&" if "?" in url else "?") + "token=" + quote(token)
        self.url = url
        self.max_buffer = max_buffer
        self._pending: deque = deque()
        self._task: Optional[asyncio.Task] = None
        self._wake: Optional[asyncio.Event] = None
        self._connected: Optional[asyncio.Event] = None
        self._incoming: Optional[asyncio.Queue] = None
        self._closing = False
        self._cancelled = False
        self._turn_open = False
        self._active_turn_id = ""
        self._turn_context: ContextVar[str] = ContextVar(f"hina_ui_turn_{id(self)}", default="")
        self._pending_questions: dict[str, asyncio.Future[str | None]] = {}

    # -- lifecycle ----------------------------------------------------------------------
    def start(self) -> None:
        """Idempotent. Needs a running event loop (every async entry point calls it for you)."""
        if self._wake is None:
            self._wake = asyncio.Event()
            self._connected = asyncio.Event()
            self._incoming = asyncio.Queue(maxsize=100)
        if self._task is None or self._task.done():
            self._closing = False
            self._task = asyncio.get_running_loop().create_task(self._run(), name="hina_ui")

    async def stop(self) -> None:
        self._closing = True
        if self._task:
            self._task.cancel()

    @property
    def connected(self) -> bool:
        return bool(self._connected and self._connected.is_set())

    @property
    def cancelled(self) -> bool:
        """True after the user pressed Stop, until the next user message."""
        return self._cancelled

    async def wait_connected(self, timeout: float = 5.0) -> bool:
        self.start()
        try:
            await asyncio.wait_for(self._connected.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def _run(self) -> None:
        try:
            import websockets
        except ImportError:
            log.error("hina_ui needs the 'websockets' package:  pip install websockets")
            return
        backoff = 0.5
        while not self._closing:
            try:
                async with websockets.connect(self.url, max_size=16 * 1024 * 1024, open_timeout=5) as ws:
                    log.info("hina_ui connected to %s", self.url.split("?")[0])
                    self._connected.set()
                    self._wake.set()  # flush anything buffered while offline
                    backoff = 0.5
                    reader = asyncio.create_task(self._read(ws))
                    writer = asyncio.create_task(self._write(ws))
                    done, pending = await asyncio.wait({reader, writer}, return_when=asyncio.FIRST_COMPLETED)
                    for p in pending:
                        p.cancel()
                    for d in done:
                        d.exception()  # mark retrieved
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("hina_ui connection problem: %s", e)
            finally:
                self._connected.clear()
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 8)

    async def _read(self, ws) -> None:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if not isinstance(msg, dict):
                continue
            kind = msg.get("type")
            if kind == "user_message":
                self._cancelled = False
                self._turn_open = True
                self._active_turn_id = str(msg.get("id") or "")
                for future in self._pending_questions.values():
                    if not future.done():
                        future.set_result(None)
            elif kind == "cancel":
                self._cancelled = True
                for future in self._pending_questions.values():
                    if not future.done():
                        future.set_result(None)
            elif kind == "question_answer":
                if str(msg.get("turnId") or "") != self._active_turn_id:
                    continue
                future = self._pending_questions.get(str(msg.get("questionId") or ""))
                if future and not future.done():
                    future.set_result(str(msg.get("answer") or "")[:2000])
                continue
            if self._incoming.full():
                self._incoming.get_nowait()  # nobody is listening (e.g. MCP subprocess): drop oldest
            self._incoming.put_nowait(msg)

    async def _write(self, ws) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._pending:
                await ws.send(self._pending[0])  # if this raises, the frame stays queued for the reconnect
                self._pending.popleft()

    async def _drain(self, timeout: float) -> None:
        end = time.monotonic() + timeout
        while self._pending and self.connected and time.monotonic() < end:
            await asyncio.sleep(0.005)

    # -- sending ------------------------------------------------------------------------
    async def send(self, frame: dict) -> bool:
        """Send an already-built frame. Returns True if the socket is connected."""
        if not frame:
            return False
        self.start()
        turn_id = self._turn_context.get() or self._active_turn_id
        if turn_id and "turnId" not in frame:
            frame = {**frame, "turnId": turn_id}
        self._turn_open = frame.get("done") is not True
        self._pending.append(json.dumps(frame, ensure_ascii=False, default=str))
        while len(self._pending) > self.max_buffer:
            self._pending.popleft()
        self._wake.set()
        if self.connected:
            await self._drain(2.0)  # keeps frames ordered w.r.t. whatever the model does next
        return self.connected

    async def emit(self, **fields: Any) -> bool:
        """bridge.emit(status="Installing…", tool={"id": "t1", "name": "run_command"}, text="…", done=False)"""
        return await self.send(build_frame(**fields))

    def set_turn(self, turn_id: str) -> None:
        """Associate MCP tool output with the browser turn that invoked it."""
        if turn_id:
            self._active_turn_id = str(turn_id)[:120]

    async def ask_user(
        self,
        prompt: str,
        options: list[str],
        *,
        kind: str = "clarification",
        allow_free_text: bool = False,
        timeout: float = 900,
    ) -> str | None:
        """Pause the current agent turn for an in-thread choice and resume on its answer."""
        self.start()
        question_id = uuid.uuid4().hex[:16]
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str | None] = loop.create_future()
        self._pending_questions[question_id] = future
        try:
            await self.send({
                "type": "question",
                "questionId": question_id,
                "prompt": str(prompt)[:800],
                "options": [str(option)[:140] for option in options[:6] if str(option).strip()],
                "kind": "approval" if kind == "approval" else "clarification",
                "allowFreeText": bool(allow_free_text),
                "done": False,
            })
            try:
                return await asyncio.wait_for(asyncio.shield(future), timeout=max(30, timeout))
            except asyncio.TimeoutError:
                return None
        finally:
            self._pending_questions.pop(question_id, None)

    async def finish(self, text: str = "") -> None:
        """Send done:true if the turn is still open. Safe to call more than once."""
        if self._turn_open or text:
            await self.send(build_frame(text=text, done=True) if text else {"done": True})

    # -- receiving ----------------------------------------------------------------------
    async def messages(self) -> AsyncIterator[dict]:
        """Yields user messages, cancellation, and music-control messages from the browser."""
        self.start()
        while True:
            yield await self._incoming.get()

    async def serve(
        self,
        handler: Callable[[str], Awaitable[Any]],
        *,
        music_control: Optional[Callable[..., Awaitable[Any]]] = None,
        music_state: Optional[Callable[[dict], Awaitable[Any]]] = None,
    ) -> None:
        """
        Run forever:   await bridge.serve(my_handler)
        `my_handler(text)` is your model loop. When it returns (or fails, or the user hits Stop)
        a done:true frame is sent for you, so the UI can never stay locked.
        """
        current: Optional[asyncio.Task] = None
        async for msg in self.messages():
            kind = msg.get("type")
            if kind == "user_message":
                if current and not current.done():
                    current.cancel()
                current = asyncio.create_task(
                    self._turn(
                        handler,
                        str(msg.get("text", "")),
                        str(msg.get("sessionId") or "")[:80],
                        bool(msg.get("thinking")),
                        list(msg.get("attachments") or []) if isinstance(msg.get("attachments"), list) else [],
                        str(msg.get("id") or "")[:120],
                    )
                )
            elif kind == "cancel" and current and not current.done():
                current.cancel()
            elif kind == "music_control" and music_control:
                action = str(msg.get("action", ""))
                if action in {"seek", "play"}:
                    await music_control(action, msg.get("position"), msg.get("videoId"))
                elif action in {"search", "recommendations"}:
                    await music_control(
                        action,
                        msg.get("position"),
                        msg.get("videoId"),
                        query=msg.get("query"),
                        offset=msg.get("offset"),
                        limit=msg.get("limit"),
                        append=msg.get("append"),
                    )
                else:
                    await music_control(action)
            elif kind == "music_state" and music_state:
                await music_state(msg)

    async def _turn(self, handler: Callable[..., Awaitable[Any]], text: str, session_id: str = "", thinking: bool = False, attachments: list[str] | None = None, turn_id: str = "") -> None:
        turn_token = self._turn_context.set(turn_id[:120])
        try:
            self.set_turn(turn_id)
            kwargs: dict[str, Any] = {}
            try:
                signature = inspect.signature(handler)
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())
                if has_varkw or "session_id" in signature.parameters:
                    kwargs["session_id"] = session_id
                if has_varkw or "thinking" in signature.parameters:
                    kwargs["thinking"] = thinking
                if has_varkw or "attachments" in signature.parameters:
                    kwargs["attachments"] = attachments or []
                if has_varkw or "turn_id" in signature.parameters:
                    kwargs["turn_id"] = turn_id
            except (TypeError, ValueError):
                pass
            await handler(text, **kwargs)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.exception("agent handler failed")
            await self.emit(error=f"{type(e).__name__}: {e}")
        finally:
            try:
                await self.finish()
            finally:
                self._turn_context.reset(turn_token)


_default: Optional[UIBridge] = None


def get_bridge() -> UIBridge:
    """Process-wide bridge (URL/token from HINA_UI_WS / HINA_UI_TOKEN)."""
    global _default
    if _default is None:
        _default = UIBridge()
    return _default


# --------------------------------------------------------------------------------------
# 3. Automatic tool cards for your real tools
# --------------------------------------------------------------------------------------


def track(fn: Optional[Callable] = None, *, name: Optional[str] = None, bridge: Optional[UIBridge] = None):
    """
    Wrap a tool so the UI shows a tool card without the model doing anything:
        running (with args) -> ok / error (with summary + output).

        @mcp.tool()
        @track                      # or @track(name="create_next_app")
        async def create_next_app(path: str): ...

    `name` is the key in model.config.ts -> tools (label + icon). Default: the function name.
    Put @track UNDER @mcp.tool().
    """

    def deco(f: Callable):
        tool_name = name or f.__name__
        is_async = inspect.iscoroutinefunction(f)
        sig = inspect.signature(f)

        @functools.wraps(f)
        async def wrapper(*a, **kw):
            b = bridge or get_bridge()
            if b.cancelled:
                return "The user pressed Stop. Do not call more tools; end your turn."
            call_id = uuid.uuid4().hex[:8]
            try:
                args = _json_safe(dict(sig.bind_partial(*a, **kw).arguments))
            except Exception:
                args = None
            await b.send({"tool": {"id": call_id, "name": tool_name, "state": "running", **({"args": args} if args else {})}})
            try:
                result = await f(*a, **kw) if is_async else await asyncio.to_thread(f, *a, **kw)
            except asyncio.CancelledError:
                if not b.cancelled:
                    await b.send({"tool": {
                        "id": call_id,
                        "name": tool_name,
                        "state": "error",
                        "summary": "Tool call stopped before it returned results.",
                    }})
                raise
            except Exception as e:
                msg = (str(e) or type(e).__name__).splitlines()[0][:160]
                await b.send({"tool": {"id": call_id, "name": tool_name, "state": "error", "summary": msg}})
                raise
            result_text = result if isinstance(result, str) else json.dumps(result, default=str)
            summary = result_text.strip().splitlines()[0][:120] if result_text.strip() else "Completed"
            final_state = "ok"
            try:
                data = json.loads(result_text) if isinstance(result_text, str) else result
                if isinstance(data, dict):
                    if isinstance(data.get("error"), str) and data["error"].strip():
                        summary = data["error"].strip().splitlines()[0][:120]
                        final_state = "error"
                    elif tool_name == "web_search" and isinstance(data.get("links"), list):
                        count = len(data["links"])
                        summary = f"{count} {'source' if count == 1 else 'sources'} found"
                    elif isinstance(data.get("count"), int) and tool_name == "search_images":
                        count = data["count"]
                        summary = f"{count} {'image' if count == 1 else 'images'} found"
                    elif isinstance(data.get("images"), list) and tool_name == "search_images":
                        count = len(data["images"])
                        summary = f"{count} {'image' if count == 1 else 'images'} found"
                    elif isinstance(data.get("summary"), str) and data["summary"].strip():
                        summary = data["summary"].strip().splitlines()[0][:120]
                    elif isinstance(data.get("content"), str) and data["content"].strip():
                        summary = data["content"].strip().splitlines()[0][:120]
                    elif isinstance(data.get("links"), list):
                        count = len(data["links"])
                        summary = f"{count} {'source' if count == 1 else 'sources'} found"
            except (TypeError, ValueError):
                pass
            # Keep activity cards informative without forwarding raw MCP payloads to the UI.
            frame_tool = {"id": call_id, "name": tool_name, "state": final_state, "summary": summary}
            await b.send({"tool": frame_tool})
            return result

        return wrapper

    return deco(fn) if fn is not None else deco


# --------------------------------------------------------------------------------------
# 4. The MCP tool the model calls
# --------------------------------------------------------------------------------------

UI_TOOL_DESCRIPTION = """Show something to the user in the chat UI. ONE call = ONE json; fill only what you have, leave the rest empty.

status    one short line about what you are doing now ("Creating Next.js app (latest)…"). icon is optional.
tool      announce a tool you use: {id, name, state:"running"} before, then the SAME id with state "ok" or "error" (+ summary) after.
text      markdown to show (**bold**, ==highlight==, * lists, tables, [links](url), > [!TIP] callouts). It is appended to earlier text.
table     {title, columns, rows}.   images [{url, alt, caption}].   links [{url, title, description}].
artifact  a file or live page: {id, title, kind:"html"|"code"|"markdown", language, content}; reuse the id to update it.
error     a visible error message.
done      true ONLY on your very last call, when you are completely finished. Until then the user's input stays locked.
"""

UI_SYSTEM_PROMPT = """You talk to the user through the `ui_send` tool.
- Start every task with ui_send(status="what you are about to do").
- Before a real action call ui_send(tool={id,name,state:"running"}); afterwards the same id with state "ok" or "error". Tools that report themselves need no extra call.
- Show results with text / table / images / links / artifact. Leave unused fields empty.
- Your LAST ui_send call must have done=true (put the final answer in its `text`). Never set done=true earlier.
"""


def register_ui_tools(mcp: Any, bridge: Optional[UIBridge] = None, name: str = "ui_send") -> Callable:
    """Register the `ui_send` tool on a FastMCP server (mcp.server.fastmcp or fastmcp)."""
    b = bridge or get_bridge()

    async def ui_send(
        status: str = "",
        icon: str = "",
        tool: Optional[ToolInfo] = None,
        text: str = "",
        table: Optional[TableInfo] = None,
        images: Optional[list[ImageInfo]] = None,
        links: Optional[list[LinkInfo]] = None,
        artifact: Optional[ArtifactInfo] = None,
        error: str = "",
        done: bool = False,
    ) -> str:
        frame = build_frame(
            status=status, icon=icon, tool=tool, text=text, table=table, images=images,
            links=links, artifact=artifact, error=error, done=done,
        )
        if not frame:
            return "Nothing sent: every field was empty."
        if b.cancelled and not done:
            return "The user pressed Stop. Send a final ui_send with done=true and stop."
        ok = await b.send(frame)
        suffix = " Turn finished." if done else ""
        return ("Sent." if ok else "Queued: the UI gateway is not connected yet.") + suffix

    mcp.tool(name=name, description=UI_TOOL_DESCRIPTION)(ui_send)
    return ui_send
