"""
ai_registry.py — Multi-Provider Tiered AI Model Registry & Caller
===================================================================

A single-file orchestration layer across configured providers:

    groq        (api1..api6 / GROQ_API_KEY)
    gemini      (gem1..gem6 / GEMINI_API_KEY)          -> google-genai SDK
    sambanova   (nova1..nova2 / SAMBANOVA_API_KEY)      -> chat completions
    cerebras    (cb1..cb5 / CEREBRAS_API_KEY)           -> Cerebras SDK
    copilot     (tk / GITHUB_PAT / Copilot environment) -> Copilot SDK

Instead of registering models "by provider", every provider is broken into
three TIERS:

    PRO    -> heaviest / smartest models available on that provider
    MID    -> balanced models (good default for code)
    LOW    -> fast/cheap models (chit-chat, MCP/JSON formatting, throwaway calls)

Every model entry knows its own provider (stored as the dict key one level
up), so once the router picks a model it already knows which provider/client
to dispatch to and in which request format.

Modes
-----
    Mode.COMPLEX      -> PRO tier only (hardest reasoning tasks)
    Mode.CODE /
    Mode.CODE_FILES   -> MID tier first, falls back to PRO
    Mode.AGENT        -> MID tier first, falls back to PRO
    Mode.SUMMARIZER   -> LOW tier first, falls back to MID
    Mode.HUMAN        -> LOW tier only  (fast, human chat-style replies)
    Mode.COMMAND      -> LOW tier only  (MCP/tool JSON formatting, groq/flash-lite style)

Failover is bounded and key-aware: each provider uses its healthy keys in
round-robin order, with per-key pacing and cooldowns, then falls through to
the next provider/model tier. No provider credential is written to logs.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import importlib.util
import json
import logging
import os
import random
import re
import threading
import time
from enum import Enum
from typing import Any, Optional, Union

import requests

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:

    def load_dotenv(*a, **k):
        return False


logger = logging.getLogger("ai_registry")
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[ai_registry] %(levelname)s: %(message)s"))
    logger.addHandler(_h)
logger.setLevel(os.environ.get("AI_CALL_LOG_LEVEL", "INFO").upper())

if os.environ.get("AI_CALL_LOG_LEVEL", "INFO").upper() != "DEBUG":
    for _noisy in ("httpx", "httpcore", "google_genai", "google.genai", "urllib3"):
        logging.getLogger(_noisy).setLevel(logging.WARNING)


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #

class Mode(str, Enum):
    COMPLEX = "complex"
    SUMMARIZER = "summarizer"
    CODE = "code"
    CODE_FILES = "code_files"
    AGENT = "agent"
    HUMAN = "human"
    COMMAND = "command"


class Format(str, Enum):
    TEXT = "text"
    JSON = "json"


class Tier(str, Enum):
    PRO = "pro"
    MID = "mid"
    LOW = "low"


MODE_TIER_ORDER: dict[Mode, list[Tier]] = {
    Mode.COMPLEX: [Tier.PRO, Tier.MID],
    Mode.CODE: [Tier.MID, Tier.PRO, Tier.LOW],
    Mode.CODE_FILES: [Tier.MID, Tier.PRO, Tier.LOW],
    Mode.AGENT: [Tier.MID, Tier.PRO, Tier.LOW],
    Mode.SUMMARIZER: [Tier.LOW, Tier.MID],
    Mode.HUMAN: [Tier.LOW, Tier.MID],
    Mode.COMMAND: [Tier.LOW, Tier.MID],
}

PROVIDER_ORDER: list[str] = ["groq", "gemini", "sambanova", "cerebras", "copilot"]


# --------------------------------------------------------------------------- #
# Model spec + the tiered registry
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class ModelSpec:
    id: str
    provider: str
    tier: Tier
    supports_json_mode: bool = False
    good_for_code: bool = False
    supports_chat: bool = True
    notes: str = ""
    max_output_tokens: int = 8192


class ModelRegistry:
    """
    PROVIDERS[provider_name][tier] -> list[str] of model ids (best first).
    MODELS[(provider, model_id)] -> ModelSpec; model ids may overlap between
    providers, so provider identity is part of the registry key.
    """

    MODELS: dict[tuple[str, str], ModelSpec] = {}

    # Groq's speech and Prompt Guard models remain in the provider catalog,
    # but do not receive ordinary conversation or synthesis requests.
    GROQ_SPECIAL = {
        "canopylabs/orpheus-arabic-saudi",
        "canopylabs/orpheus-v1-english",
        "meta-llama/llama-prompt-guard-2-22m",
        "meta-llama/llama-prompt-guard-2-86m",
    }

    PROVIDERS: dict[str, dict[Tier, list[str]]] = {
        "groq": {
            Tier.PRO: ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"],
            Tier.MID: ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-safeguard-20b"],
            Tier.LOW: [
                "qwen/qwen3.8-27b",
                "allam-2-7b",
                "openai/gpt-oss-20b",
                "openai/gpt-oss-safeguard-20b",
                "canopylabs/orpheus-arabic-saudi",
                "canopylabs/orpheus-v1-english",
                "meta-llama/llama-prompt-guard-2-22m",
                "meta-llama/llama-prompt-guard-2-86m",
            ],
        },
        "gemini": {
            Tier.PRO: ["gemini-4-hydrogen", "gemini-3.8-flash"],
            Tier.MID: ["gemini-3.6-flash", "gemma-4-31b-it", "gemma-4-26b-a4b-it"],
            Tier.LOW: ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        },
        "sambanova": {
            Tier.PRO: ["GLM-5.3", "MiniMax-M3.1-Flash"],
            Tier.MID: ["gpt-oss-120b"],
            Tier.LOW: ["gemma-4-31B-it"],
        },
        "cerebras": {
            Tier.PRO: ["gpt-oss-120b"],
            Tier.MID: ["qwen-3.8-27b"],
            Tier.LOW: ["qwen-3.8-27b"],
        },
        "copilot": {
            Tier.PRO: ["auto"],
            Tier.MID: [],
            Tier.LOW: [],
        },
    }

    @classmethod
    def _build(cls):
        if cls.MODELS:
            return
        json_native = {
            "openai/gpt-oss-120b", "openai/gpt-oss-20b", "openai/gpt-oss-safeguard-20b",
            "qwen/qwen3.8-27b", "gpt-oss-120b", "qwen-3.8-27b",
            "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite", "gemini-4-hydrogen",
        }
        for provider, tiers in cls.PROVIDERS.items():
            for tier, ids in tiers.items():
                for mid in ids:
                    special_groq = provider == "groq" and mid in cls.GROQ_SPECIAL
                    output_limits = {
                        ("groq", "qwen/qwen3.8-27b"): 8192,
                        ("groq", "openai/gpt-oss-20b"): 65536,
                        ("groq", "openai/gpt-oss-120b"): 65536,
                    }
                    cls.MODELS.setdefault((provider, mid), ModelSpec(
                        id=mid,
                        provider=provider,
                        tier=tier,
                        supports_json_mode=mid in json_native,
                        good_for_code=tier in (Tier.MID, Tier.PRO),
                        supports_chat=not special_groq,
                        max_output_tokens=output_limits.get((provider, mid), 8192),
                    ))

    @classmethod
    def candidates(cls, mode: Mode) -> list[ModelSpec]:
        cls._build()
        out: list[ModelSpec] = []
        seen: set[tuple[str, str]] = set()
        for tier in MODE_TIER_ORDER.get(mode, [Tier.LOW]):
            provider_models = {
                provider: cls.PROVIDERS.get(provider, {}).get(tier, [])
                for provider in PROVIDER_ORDER
            }
            max_models = max((len(models) for models in provider_models.values()), default=0)
            for model_index in range(max_models):
                for provider in PROVIDER_ORDER:
                    models = provider_models[provider]
                    if model_index >= len(models):
                        continue
                    mid = models[model_index]
                    key = (provider, mid)
                    spec = cls.MODELS[key]
                    if key in seen or not spec.supports_chat:
                        continue
                    seen.add(key)
                    out.append(spec)
        copilot = cls.MODELS.get(("copilot", "auto"))
        if copilot and copilot not in out:
            out.append(copilot)
        return out


# --------------------------------------------------------------------------- #
# Cooldown tracker
# --------------------------------------------------------------------------- #

class CooldownTracker:
    def __init__(self):
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def mark(self, model_id: str, seconds: float):
        duration = max(float(seconds), 0.5)
        with self._lock:
            self._until[model_id] = time.time() + duration
        logger.warning("Cooling down '%s' for %.1fs", model_id, duration)

    def is_cooling(self, model_id: str) -> bool:
        with self._lock:
            exp = self._until.get(model_id)
            if exp is None:
                return False
            if time.time() >= exp:
                del self._until[model_id]
                return False
            return True

    def parse_retry_after(self, headers: dict) -> float:
        norm = {str(k).lower(): v for k, v in (headers or {}).items()}
        ra = norm.get("retry-after")
        if ra:
            try:
                return float(ra)
            except ValueError:
                pass
        for key in ("x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
            v = norm.get(key)
            if v:
                secs = self._parse_duration(str(v))
                if secs is not None:
                    return secs
        return 5.0

    @staticmethod
    def _parse_duration(s: str) -> Optional[float]:
        m = re.match(r"(?:(\d+)m)?([\d.]+)s", s.strip())
        if not m:
            return None
        minutes = float(m.group(1)) if m.group(1) else 0.0
        seconds = float(m.group(2))
        return minutes * 60 + seconds


# --------------------------------------------------------------------------- #
# JSON sanitization
# --------------------------------------------------------------------------- #

class JSONSanitizer:
    FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

    @classmethod
    def extract_and_parse(cls, raw: str) -> Optional[Any]:
        if not isinstance(raw, str) or not raw.strip():
            return None
        for c in cls._candidates(raw):
            parsed = cls._try_parse(c)
            if parsed is not None:
                return parsed
        return None

    @classmethod
    def _candidates(cls, raw: str) -> list[str]:
        raw = raw.strip()
        out = [raw]
        for m in cls.FENCE_RE.finditer(raw):
            out.append(m.group(1).strip())
        span = cls._largest_bracket_span(raw)
        if span:
            out.append(span)
        return out

    @staticmethod
    def _largest_bracket_span(raw: str) -> Optional[str]:
        best = None
        for open_c, close_c in (("{", "}"), ("[", "]")):
            start = raw.find(open_c)
            if start == -1:
                continue
            depth = 0
            end = None
            in_str = False
            escape = False
            for i in range(start, len(raw)):
                ch = raw[i]
                if in_str:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == open_c:
                    depth += 1
                elif ch == close_c:
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            if end is not None:
                candidate = raw[start : end + 1]
                if best is None or len(candidate) > len(best):
                    best = candidate
        return best

    @classmethod
    def _try_parse(cls, s: str) -> Optional[Any]:
        if not s:
            return None
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            pass
        repaired = cls._repair(s)
        try:
            return json.loads(repaired)
        except json.JSONDecodeError:
            return None

    @staticmethod
    def _repair(s: str) -> str:
        s = s.strip()
        s = re.sub(r",\s*([}\]])", r"\1", s)
        if s.count('"') < s.count("'"):
            s = re.sub(r"(?<![\\])'", '"', s)
        last_curly = s.rfind("}")
        last_square = s.rfind("]")
        last = max(last_curly, last_square)
        if last != -1:
            s = s[: last + 1]
        s = re.sub(r"//.*?$", "", s, flags=re.MULTILINE)
        s = re.sub(r"(?m)^\s*#.*$", "", s)
        s = re.sub(r"\bNaN\b", "null", s)
        s = re.sub(r"\b-?Infinity\b", "null", s)
        return s


# --------------------------------------------------------------------------- #
# Code-files block parsing (for MCP-style file writing)
# --------------------------------------------------------------------------- #

CODE_FILE_START = "--------start of code------"
CODE_FILE_END = "-----end of code------"
FILE_HEADER_RE = re.compile(r"^#{1,3}\s*FILE:\s*(.+?)\s*$", re.MULTILINE)


def build_code_files_instruction() -> str:
    return (
        "\n\nWhen you produce code, you MUST wrap ALL files between the exact "
        f"markers `{CODE_FILE_START}` and `{CODE_FILE_END}` (each on its own "
        "line, verbatim, no markdown fences around them). Inside that block, "
        "start every file with a line `### FILE: <relative/path/filename.ext>` "
        "followed by the raw file content (no backtick fences). Multiple files "
        "are allowed, each with its own `### FILE:` header. No explanation "
        "inside the block — only marker lines, headers, and raw code."
    )


def parse_code_files(text: str) -> Optional[dict[str, str]]:
    start = text.find(CODE_FILE_START)
    end = text.find(CODE_FILE_END)
    if start == -1 or end == -1 or end <= start:
        return None
    block = text[start + len(CODE_FILE_START) : end]
    headers = list(FILE_HEADER_RE.finditer(block))
    if not headers:
        return None
    files: dict[str, str] = {}
    for i, h in enumerate(headers):
        fname = h.group(1).strip()
        content_start = h.end()
        content_end = headers[i + 1].start() if i + 1 < len(headers) else len(block)
        files[fname] = block[content_start:content_end].strip("\n")
    return files


# --------------------------------------------------------------------------- #
# Mode -> system prompt shaping
# --------------------------------------------------------------------------- #

def shape_system_prompt(base_prompt: str, mode: Mode) -> str:
    addenda = {
        Mode.COMPLEX: (
            "\n\nMode: COMPLEX. This is a hard reasoning task — think it through "
            "carefully, check your own logic, and prefer correctness over speed."
        ),
        Mode.SUMMARIZER: (
            "\n\nMode: SUMMARIZER. Be concise and information-dense. No filler, "
            "no restating the question, no meta-commentary."
        ),
        Mode.CODE: (
            "\n\nMode: CODE. Return code in a single fenced block. Give a short "
            "explanation only if it materially helps; otherwise just the code."
        ),
        Mode.CODE_FILES: build_code_files_instruction(),
        Mode.AGENT: (
            "\n\nMode: AGENT. You are one agent in a multi-agent pipeline. "
            "Assume your output may be consumed by another agent or automated "
            "system. Be structured and unambiguous. State assumptions explicitly."
        ),
        Mode.HUMAN: (
            "\n\nMode: HUMAN. Write for a person reading in a chat UI: warm, "
            "natural, and to the point."
        ),
        Mode.COMMAND: (
            "\n\nMode: COMMAND. You are formatting output for an MCP/tool "
            "pipeline. Be fast, terse, and exact — output only what's asked."
        ),
    }
    return base_prompt + addenda.get(mode, "")


def build_injections_block(
    memory: Optional[Union[str, list, dict]] = None,
    agent_injection: Optional[Union[str, dict]] = None,
    retry_injection: Optional[dict] = None,
) -> str:
    parts = []
    if memory:
        mem_str = memory if isinstance(memory, str) else json.dumps(memory, ensure_ascii=False, indent=2)
        parts.append(f"### MEMORY (prior context you should use)\n{mem_str}")
    if agent_injection:
        agent_str = (
            agent_injection
            if isinstance(agent_injection, str)
            else json.dumps(agent_injection, ensure_ascii=False, indent=2)
        )
        parts.append(f"### UPSTREAM AGENT OUTPUT\n{agent_str}")
    if retry_injection:
        prev_code = retry_injection.get("previous_code")
        error = retry_injection.get("error", "")
        prev_str = (
            json.dumps(prev_code, ensure_ascii=False, indent=2)
            if isinstance(prev_code, dict)
            else str(prev_code or "")
        )
        parts.append(
            "### RETRY — PREVIOUS ATTEMPT FAILED\n"
            f"--- previous code ---\n{prev_str}\n\n--- execution error ---\n{error}\n"
        )
    return "\n\n".join(parts)


def _json_instruction(schema_hint: Optional[Union[dict, str]]) -> str:
    hint = ""
    if schema_hint:
        hint_str = schema_hint if isinstance(schema_hint, str) else json.dumps(schema_hint, indent=2)
        hint = (
            f"\nSchema/shape to follow (the values below are placeholders "
            f"showing type/shape ONLY -- never copy them literally):\n{hint_str}\n\n"
            "RULES:\n"
            "  1. Every value must come from the actual USER QUERY or the "
            "provided data -- never reuse the placeholder text shown above.\n"
            "  2. If a field's placeholder mentions 'query', copy the user's "
            "query into it verbatim -- do not summarize, translate, or replace it.\n"
            "  3. If a field's placeholder says a value must be one of a fixed "
            "set (e.g. 'must be EXACTLY one of: [...]'), use one of those exact "
            "strings and nothing else.\n"
            "  4. Only use values that actually appear in any data provided "
            "above -- never invent a name, id, or field value that isn't in it.\n"
            "  5. If nothing provided actually matches the query, say so using "
            "whatever the schema's 'none' value is (e.g. 'NONE') rather than "
            "guessing a plausible-looking answer.\n"
        )
    return (
        "\n\nOutput format: JSON ONLY. Respond with a single valid JSON value "
        "(object or array). No markdown fences, no prose, no comments, no "
        f"trailing commas.{hint}"
    )


# --------------------------------------------------------------------------- #
# API key pools (.env driven)
# --------------------------------------------------------------------------- #

class KeyPool:
    """Deduplicated key rotation with pacing and per-key cooldown tracking."""

    def __init__(self, env_names: list[str], min_interval: float = 0.15):
        keys: list[str] = []
        for name in env_names:
            v = os.environ.get(name)
            if v and v.strip():
                clean = v.strip()
                if clean not in keys:
                    keys.append(clean)
        self.keys = keys
        self.idx = 0
        self.min_interval = max(0.0, float(min_interval))
        self._next_request: dict[str, float] = {}
        self._provider_next_request = 0.0
        self._cooldown_until: dict[str, float] = {}
        self._failures: dict[str, int] = {}
        self._lock = threading.Lock()

    def current(self) -> Optional[str]:
        with self._lock:
            return self.keys[self.idx] if self.keys else None

    def ordered(self) -> list[str]:
        """Return credentials once each, starting at the current round-robin slot."""
        with self._lock:
            if not self.keys:
                return []
            return self.keys[self.idx:] + self.keys[:self.idx]

    def advance_after(self, key: str) -> None:
        with self._lock:
            if key in self.keys:
                self.idx = (self.keys.index(key) + 1) % len(self.keys)

    def rotate(self):
        with self._lock:
            if self.keys:
                self.idx = (self.idx + 1) % len(self.keys)

    def usable(self, key: str) -> bool:
        fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
        with self._lock:
            until = self._cooldown_until.get(fingerprint, 0.0)
            if until <= time.monotonic():
                self._cooldown_until.pop(fingerprint, None)
                return True
            return False

    def pace(self, key: str) -> None:
        fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
        with self._lock:
            now = time.monotonic()
            start = max(now, self._provider_next_request, self._next_request.get(fingerprint, now))
            self._provider_next_request = start + self.min_interval
            self._next_request[fingerprint] = start + self.min_interval
        delay = start - now
        if delay > 0:
            time.sleep(delay)

    def cool(self, key: str, seconds: float, *, exponential: bool = True) -> float:
        fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
        with self._lock:
            failures = self._failures.get(fingerprint, 0) + 1
            self._failures[fingerprint] = failures
            multiplier = min(2 ** (failures - 1), 8) if exponential else 1
            duration = min(300.0, max(1.0, float(seconds)) * multiplier)
            duration += random.uniform(0.05, min(1.0, duration * 0.1))
            self._cooldown_until[fingerprint] = max(
                self._cooldown_until.get(fingerprint, 0.0), time.monotonic() + duration
            )
            return duration

    def __len__(self):
        return len(self.keys)


# --------------------------------------------------------------------------- #
# Result container
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class AIResult:
    ok: bool
    text: str = ""
    data: Any = None
    code_files: Optional[dict[str, str]] = None
    model_used: Optional[str] = None
    provider: Optional[str] = None
    tier: Optional[str] = None
    attempts: list[dict] = dataclasses.field(default_factory=list)
    error: Optional[str] = None
    raw_response: Optional[dict] = None
    finish_reason: Optional[str] = None


# --------------------------------------------------------------------------- #
# AICaller
# --------------------------------------------------------------------------- #

class AICaller:
    GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
    SAMBANOVA_URL = "https://api.sambanova.ai/v1/chat/completions"
    GEMINI_MIN_TIMEOUT_SECONDS = 15.0

    def __init__(
        self,
        temperature: float = 0.4,
        max_tokens: int = 8192,
        request_timeout: int = 25,
    ):
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.request_timeout = max(3, min(45, int(request_timeout)))
        try:
            self.max_attempts = min(32, max(1, int(os.getenv("AI_MAX_MODEL_ATTEMPTS", "24"))))
        except ValueError:
            self.max_attempts = 24
        try:
            self.max_call_seconds = max(15, min(120, int(os.getenv("AI_CALL_BUDGET_SECONDS", "45"))))
        except ValueError:
            self.max_call_seconds = 45
        try:
            self.max_continuations = max(0, min(3, int(os.getenv("AI_MAX_CONTINUATIONS", "2"))))
        except ValueError:
            self.max_continuations = 2

        self.keypools: dict[str, Any] = {
            "groq": KeyPool(["GROQ_API_KEY", "api1", "api2", "api3", "api4", "api5", "api6"], 0.12),
            "gemini": KeyPool(["GEMINI_API_KEY", "gem1", "gem2", "gem3", "gem4", "gem5", "gem6"], 0.35),
            "sambanova": KeyPool(["SAMBANOVA_API_KEY", "nova1", "nova2"], 0.35),
            "cerebras": KeyPool(["CEREBRAS_API_KEY", "cb1", "cb2", "cb3", "cb4", "cb5"], 1.0),
            "copilot": KeyPool(["COPILOT_GITHUB_TOKEN", "tk", "GITHUB_PAT", "GITHUB_COPILOT_API_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"], 0.25),
        }
        logger.info(
            "Provider API key counts: %s",
            {provider: len(pool) for provider, pool in self.keypools.items()},
        )
        self.cooldowns = CooldownTracker()
        self._invalid_key_fingerprints: set[tuple[str, str]] = set()
        self._provider_cooldown_until: dict[str, float] = {}
        self._provider_cooldown_lock = threading.Lock()
        self._disabled_providers: set[str] = set()
        self._model_max_chars: dict[tuple[str, str], int] = {}
        self._preflight_sdks()
        self._sdk_clients: dict[tuple[str, str], Any] = {}
        self._sdk_client_lock = threading.Lock()
        self._http_local = threading.local()

    def _preflight_sdks(self) -> None:
        """Disable optional SDK providers up front when their package is missing."""
        sdk_modules = {
            "gemini": "google.genai",
            "cerebras": "cerebras.cloud.sdk",
            "copilot": "copilot",
        }
        for provider, module_name in sdk_modules.items():
            try:
                if importlib.util.find_spec(module_name) is None:
                    self._disabled_providers.add(provider)
                    logger.info("Disabling provider '%s': %s is not installed.", provider, module_name)
            except (ImportError, ValueError):
                self._disabled_providers.add(provider)
                logger.info("Disabling provider '%s': %s is unavailable.", provider, module_name)

    def call(
        self,
        prompt: str,
        query: str,
        mode: Mode = Mode.HUMAN,
        format: Format = Format.TEXT,
        json_schema_hint: Optional[Union[dict, str]] = None,
        memory=None,
        agent_injection=None,
        retry_injection: Optional[dict] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        thinking: bool = False,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
    ) -> AIResult:
        system_prompt = shape_system_prompt(prompt, mode)
        if format == Format.JSON:
            system_prompt += _json_instruction(json_schema_hint)

        injections = build_injections_block(memory, agent_injection, retry_injection)
        user_content = query + (("\n\n" + injections) if injections else "")

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        normalized_tools = [t for t in (tools or []) if isinstance(t, dict)] or None
        normalized_tool_choice = tool_choice
        if not normalized_tools:
            normalized_tool_choice = None
        elif normalized_tool_choice == "none":
            # Never send tool_choice="none" alongside active tool definitions.
            normalized_tool_choice = "auto"

        candidates = ModelRegistry.candidates(mode)
        attempts: list[dict] = []
        last_failure_reason: Optional[str] = None
        invalid_key_fingerprints = self._invalid_key_fingerprints
        attempt_budget_used = 0
        provider_cooldowns: dict[str, float] = {}
        tried_keys: dict[str, set[str]] = {}
        effective_budget = max(self.max_call_seconds, 75) if mode in (Mode.CODE, Mode.CODE_FILES) else self.max_call_seconds
        deadline = time.monotonic() + effective_budget
        prompt_chars = len(system_prompt) + len(user_content)
        logger.debug('AI call mode=%s est_tokens=%d', mode.value, prompt_chars // 4)
        self._http_local.deadline = deadline
        self._http_local.request_timeout = max(self.request_timeout, 30) if mode in (Mode.CODE, Mode.CODE_FILES) else self.request_timeout

        def call_model(spec: ModelSpec, request_messages: list[dict], key: str) -> dict:
            nonlocal attempt_budget_used, last_failure_reason
            pool = self.keypools[spec.provider]
            pool.pace(key)
            if time.monotonic() >= deadline:
                return {"status": "budget_exhausted", "log": {"model": spec.id, "provider": spec.provider}}
            attempt_budget_used += 1
            requested_tokens = max_tokens or self.max_tokens
            model_limit = max(256, int(spec.max_output_tokens or self.max_tokens))
            effective_tokens = max(256, min(int(requested_tokens), model_limit))
            outcome = self._dispatch(
                spec,
                request_messages,
                format,
                temperature,
                effective_tokens,
                key=key,
                thinking=thinking,
                tools=normalized_tools,
                tool_choice=normalized_tool_choice,
            )
            raw_log = outcome.get("log", {})
            status_code = raw_log.get("status_code")
            detail = str(raw_log.get("body") or raw_log.get("error") or "").lower()
            is_tool_choice_error = "tool_use_failed" in detail or "tool choice" in detail or "tool_choice" in detail
            if (
                status_code == 400
                and not is_tool_choice_error
                and effective_tokens > 4096
                and spec.provider in {"groq", "sambanova", "cerebras"}
            ):
                outcome = self._dispatch(
                    spec,
                    request_messages,
                    format,
                    temperature,
                    4096,
                    key=key,
                    thinking=thinking,
                    tools=normalized_tools,
                    tool_choice=normalized_tool_choice,
                )
                raw_log = outcome.get("log", {})
                status_code = raw_log.get("status_code")
                detail = str(raw_log.get("body") or raw_log.get("error") or "").lower()
            attempts.append({
                "model": spec.id, "provider": spec.provider,
                "status_code": status_code, "status": outcome.get("status"),
                "finish_reason": outcome.get("finish_reason"),
            })
            if outcome.get("status") in {"ok", "truncated"}:
                return outcome

            last_failure_reason = (
                f"{spec.provider} returned HTTP {status_code}"
                if isinstance(status_code, int) else f"{spec.provider} request failed"
            )
            model_key = f"{spec.provider}:{spec.id}"
            if "not installed" in detail:
                self._disabled_providers.add(spec.provider)
            elif status_code == 413:
                prev_cap = self._model_max_chars.get((spec.provider, spec.id))
                new_cap = max(1000, prompt_chars - 200)
                self._model_max_chars[(spec.provider, spec.id)] = min(prev_cap, new_cap) if prev_cap else new_cap
            elif outcome.get("status") == "billing_error" or status_code == 402:
                self._disabled_providers.add(spec.provider)
                logger.warning("Disabling provider '%s' for this process due to billing/quota error (HTTP 402).", spec.provider)
            elif status_code == 400 and ("tool_use_failed" in detail or "tool choice" in detail or "tool_choice" in detail):
                self.cooldowns.mark(model_key, 120.0)
            invalid_model = status_code == 404 or (
                status_code == 400 and "model" in detail and any(phrase in detail for phrase in (
                    "not found", "does not exist", "not available", "unsupported", "invalid model"
                ))
            )
            if invalid_model:
                self.cooldowns.mark(model_key, 3600.0)
            elif outcome.get("status") == "rate_limited":
                exhausted = "quota" in detail or "insufficient_quota" in detail
                pool.cool(key, max(10.0 if exhausted else 1.0, outcome.get("cooldown_seconds", 5.0)),
                          exponential=not exhausted)
            elif outcome.get("status") == "server_error":
                pool.cool(key, outcome.get("cooldown_seconds", 2.0))
            elif status_code == 403 and any(token in detail for token in ("rate", "abuse", "ip", "blocked")):
                provider_cooldowns[spec.provider] = time.monotonic() + 60.0
                with self._provider_cooldown_lock:
                    self._provider_cooldown_until[spec.provider] = time.monotonic() + 60.0
                pool.cool(key, 60.0)
            elif outcome.get("status") == "auth_error":
                rejected = status_code == 401 or any(token in detail for token in (
                    "invalid_api_key", "incorrect api key", "api_key_invalid", "invalid token"
                ))
                if rejected:
                    fingerprint = (spec.provider, hashlib.sha256(key.encode("utf-8")).hexdigest())
                    invalid_key_fingerprints.add(fingerprint)
                    logger.warning("Skipping a rejected %s credential for this process.", spec.provider)
            logger.warning(
                "Provider attempt failed: provider=%s model=%s status=%s detail=%s",
                spec.provider,
                spec.id,
                status_code or outcome.get("status"),
                str(raw_log.get("body") or raw_log.get("error") or "")[:140].replace("\n", " "),
            )
            return outcome

        for spec in candidates:
            if attempt_budget_used >= self.max_attempts or time.monotonic() >= deadline:
                break
            if spec.provider in self._disabled_providers:
                continue
            if time.monotonic() < provider_cooldowns.get(spec.provider, 0.0):
                continue
            with self._provider_cooldown_lock:
                if time.monotonic() < self._provider_cooldown_until.get(spec.provider, 0.0):
                    continue
            if self.cooldowns.is_cooling(f"{spec.provider}:{spec.id}"):
                continue
            max_chars_cap = self._model_max_chars.get((spec.provider, spec.id))
            if max_chars_cap is not None and prompt_chars >= max_chars_cap:
                continue

            pool = self.keypools.get(spec.provider)
            if not pool:
                continue

            for key in pool.ordered():
                if attempt_budget_used >= self.max_attempts or time.monotonic() >= deadline:
                    break
                key_fingerprint = (spec.provider, hashlib.sha256(key.encode("utf-8")).hexdigest())
                fingerprint = key_fingerprint[1]
                if fingerprint in tried_keys.setdefault(spec.provider, set()):
                    continue
                if key_fingerprint in invalid_key_fingerprints or not pool.usable(key):
                    continue

                outcome = call_model(spec, messages, key)
                pool.advance_after(key)
                if outcome["status"] in {"ok", "truncated"}:
                    outcome = self._continue_truncated(
                        spec=spec,
                        messages=messages,
                        first_outcome=outcome,
                        format=format,
                        mode=mode,
                        key=key,
                        max_tokens=max_tokens,
                        call_model=call_model,
                    )
                if outcome["status"] == "ok":
                    return self._finalize(outcome, mode, spec, attempts)

                if outcome["status"] == "billing_error" or spec.provider in self._disabled_providers:
                    break

                if outcome["status"] in {"rate_limited", "auth_error"}:
                    tried_keys[spec.provider].add(fingerprint)
                    if time.monotonic() < provider_cooldowns.get(spec.provider, 0.0):
                        break
                    continue

                if outcome["status"] == "json_invalid" and attempt_budget_used < self.max_attempts:
                    retry_messages = messages + [
                        {"role": "assistant", "content": outcome.get("raw_text", "")},
                        {
                            "role": "user",
                            "content": "That was not valid JSON. Return ONLY valid JSON, nothing else.",
                        },
                    ]
                    retry_outcome = call_model(spec, retry_messages, key)
                    if retry_outcome["status"] == "ok":
                        return self._finalize(retry_outcome, mode, spec, attempts)
                    if retry_outcome["status"] in {"rate_limited", "auth_error"}:
                        tried_keys[spec.provider].add(fingerprint)
                # A model error (for example, an unsupported model ID) should
                # fall through to the next model without burning every key.
                break

        detail = f" ({last_failure_reason})" if last_failure_reason else ""
        return AIResult(
            ok=False,
            error=f"All provider/model/key combinations failed for this mode.{detail}",
            attempts=attempts,
        )

    @staticmethod
    def _finish_reason(raw: Any, fallback: Any = None) -> Optional[str]:
        if fallback is not None:
            return str(getattr(fallback, "value", fallback))
        if not isinstance(raw, dict):
            return None
        choices = raw.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            reason = choices[0].get("finish_reason")
            if reason is not None:
                return str(reason)
        candidates = raw.get("candidates")
        if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
            reason = candidates[0].get("finishReason") or candidates[0].get("finish_reason")
            if reason is not None:
                return str(getattr(reason, "value", reason))
        return None

    @staticmethod
    def _is_truncated(reason: Optional[str], status: Optional[str] = None) -> bool:
        normalized = (reason or "").strip().casefold().replace("-", "_")
        return status == "truncated" or normalized in {
            "length", "max_tokens", "max_output_tokens", "max_completion_tokens", "incomplete",
        }

    def _continue_truncated(
        self,
        *,
        spec: ModelSpec,
        messages: list[dict],
        first_outcome: dict,
        format: Format,
        mode: Mode,
        key: str,
        max_tokens: Optional[int],
        call_model,
    ) -> dict:
        """Append bounded provider continuations, then validate the stitched result."""
        outcome = first_outcome
        text = str(outcome.get("text") or outcome.get("raw_text") or "")
        reason = outcome.get("finish_reason")
        if not self._is_truncated(reason, outcome.get("status")):
            return outcome
        if not text.strip():
            return {**outcome, "status": "incomplete"}

        continuation_prompt = (
            "Continue from the exact end of the previous assistant output. Return only the missing suffix; "
            "do not repeat, summarize, wrap in a new code fence, or restart the output. Preserve its format."
        )
        for _ in range(self.max_continuations):
            if time.monotonic() >= getattr(self._http_local, "deadline", float("inf")):
                break
            continuation_messages = [
                *messages,
                {"role": "assistant", "content": text},
                {"role": "user", "content": continuation_prompt},
            ]
            chunk = call_model(spec, continuation_messages, key)
            chunk_text = str(chunk.get("text") or chunk.get("raw_text") or "")
            if not chunk_text:
                return {**chunk, "status": "incomplete", "raw_text": text}
            overlap_limit = min(len(text), len(chunk_text), 5000)
            overlap = next(
                (size for size in range(overlap_limit, 0, -1) if text[-size:] == chunk_text[:size]),
                0,
            )
            chunk_text = chunk_text[overlap:]
            if not chunk_text:
                return {**outcome, "status": "incomplete", "text": text, "raw_text": text}
            text += chunk_text
            reason = chunk.get("finish_reason")
            if self._is_truncated(reason, chunk.get("status")):
                continue

            stitched = self._format_outcome(
                spec,
                text,
                chunk.get("raw") or outcome.get("raw") or {},
                format,
                finish_reason=reason,
            )
            if stitched.get("status") == "ok":
                return stitched
            if stitched.get("status") == "json_invalid":
                return stitched
            return {**stitched, "raw_text": text}
        return {
            **outcome,
            "status": "incomplete",
            "text": text,
            "raw_text": text,
            "finish_reason": reason,
            "log": {**outcome.get("log", {}), "error": "continuation_budget_exhausted"},
        }

    # ------------------------------------------------------------------ #
    # Dispatch
    # ------------------------------------------------------------------ #

    def _dispatch(
        self,
        spec: ModelSpec,
        messages,
        format,
        temperature,
        max_tokens,
        *,
        key: Optional[str] = None,
        thinking: bool = False,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
    ) -> dict:
        if spec.provider == "groq":
            return self._call_chat_completions(
                spec,
                messages,
                format,
                temperature,
                max_tokens,
                url=self.GROQ_URL,
                key=key,
                tools=tools,
                tool_choice=tool_choice,
            )
        if spec.provider == "sambanova":
            return self._call_chat_completions(
                spec,
                messages,
                format,
                temperature,
                max_tokens,
                url=self.SAMBANOVA_URL,
                key=key,
                tools=tools,
                tool_choice=tool_choice,
            )
        if spec.provider == "gemini":
            return self._call_gemini(spec, messages, format, temperature, max_tokens, key=key, thinking=thinking)
        if spec.provider == "cerebras":
            return self._call_cerebras(spec, messages, format, temperature, max_tokens, key=key)
        if spec.provider == "copilot":
            return self._call_copilot(spec, messages, format, temperature, max_tokens, key=key)

        return {
            "status": "error",
            "log": {"model": spec.id, "provider": spec.provider, "error": "unknown_provider"},
        }

    def _call_chat_completions(
        self,
        spec: ModelSpec,
        messages,
        format,
        temperature,
        max_tokens,
        *,
        url: str,
        key: Optional[str],
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
    ) -> dict:
        if not key:
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "missing_api_key"},
            }

        payload: dict[str, Any] = {
            "model": spec.id,
            "messages": messages,
            "temperature": temperature if temperature is not None else self.temperature,
        }
        output_limit = max_tokens or self.max_tokens
        if spec.provider == "groq":
            payload["max_completion_tokens"] = output_limit
        else:
            payload["max_tokens"] = output_limit
        if format == Format.JSON and spec.supports_json_mode:
            payload["response_format"] = {"type": "json_object"}
        if tools:
            payload["tools"] = tools
            if tool_choice and tool_choice != "none":
                payload["tool_choice"] = tool_choice

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        proxies = self._provider_proxies(spec.provider)

        try:
            session = getattr(self._http_local, "session", None)
            if session is None:
                session = requests.Session()
                self._http_local.session = session
            resp = session.post(
                url, headers=headers, json=payload, timeout=self._effective_timeout(),
                proxies=proxies or None,
            )
        except (requests.Timeout, requests.ConnectionError) as e:
            return {
                "status": "server_error",
                "cooldown_seconds": 3.0,
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "error": f"{type(e).__name__}: {e}",
                },
            }
        except requests.RequestException as e:
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": str(e)},
            }

        if resp.status_code == 402 or "payment_method_required" in resp.text.lower():
            return {
                "status": "billing_error",
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "status_code": resp.status_code,
                    "body": resp.text[:300],
                },
            }
        if resp.status_code == 429:
            cooldown = self.cooldowns.parse_retry_after(dict(resp.headers))
            body = resp.text[:300]
            if "insufficient_quota" in body.lower():
                cooldown = max(cooldown, 3600.0)
            return {
                "status": "rate_limited",
                "cooldown_seconds": cooldown,
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "status_code": 429,
                    "cooldown": cooldown,
                    "body": body,
                },
            }
        if resp.status_code in (500, 502, 503, 504):
            return {
                "status": "server_error",
                "cooldown_seconds": 3.0,
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "status_code": resp.status_code,
                    "body": resp.text[:300],
                },
            }
        if resp.status_code in (401, 403):
            return {
                "status": "auth_error",
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "status_code": resp.status_code,
                    "body": resp.text[:300],
                },
            }
        if resp.status_code >= 400:
            return {
                "status": "error",
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "status_code": resp.status_code,
                    "body": resp.text[:500],
                },
            }

        try:
            data = resp.json()
        except (ValueError, requests.exceptions.JSONDecodeError) as e:
            return {
                "status": "error",
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "status_code": resp.status_code,
                    "error": f"invalid_json_response: {e}",
                    "body": resp.text[:300],
                },
            }

        if not isinstance(data, dict):
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "non_dict_json_response"},
            }

        try:
            choice = data["choices"][0]
            message = choice["message"]
            raw_content = message.get("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "malformed_response"},
            }

        if isinstance(raw_content, list):
            text = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in raw_content
            )
        else:
            text = "" if raw_content is None else str(raw_content)

        finish_reason = self._finish_reason(data)
        if not text.strip() and not self._is_truncated(finish_reason):
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "empty_content"},
            }

        return self._format_outcome(spec, text, data, format, finish_reason=finish_reason)

    @staticmethod
    def _provider_proxies(provider: str) -> dict[str, str]:
        prefix = re.sub(r"[^A-Z0-9]", "_", provider.upper())
        proxies = {}
        for scheme in ("http", "https"):
            proxy = os.getenv(f"{prefix}_{scheme.upper()}_PROXY")
            if proxy:
                proxies[scheme] = proxy
        return proxies

    def _effective_timeout(self) -> float:
        deadline = getattr(self._http_local, "deadline", None)
        base_timeout = float(getattr(self._http_local, "request_timeout", self.request_timeout))
        remaining = deadline - time.monotonic() if deadline is not None else base_timeout
        return max(1.0, min(base_timeout, remaining))

    def _cached_sdk_client(self, provider: str, key: str, factory, *, variant: str = ""):
        fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
        cache_key = (provider, f"{fingerprint}:{variant}")
        with self._sdk_client_lock:
            client = self._sdk_clients.get(cache_key)
            if client is None:
                client = factory()
                self._sdk_clients[cache_key] = client
            return client

    def _call_gemini(self, spec: ModelSpec, messages, format, temperature, max_tokens, *, key: Optional[str], thinking: bool = False) -> dict:
        if not key:
            return {"status": "error", "log": {"model": spec.id, "provider": "gemini", "error": "missing_api_key"}}
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            return {"status": "error", "log": {"model": spec.id, "provider": "gemini", "error": "google-genai not installed"}}

        system_msg = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
        user_msg = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") != "system")
        try:
            proxy = self._provider_proxies("gemini").get("https") or self._provider_proxies("gemini").get("http")
            # Enforce >= 15s deadline across all Gemini/Gemma calls (Google API rejects < 10s).
            timeout_seconds = max(self.GEMINI_MIN_TIMEOUT_SECONDS, self._effective_timeout())
            timeout_ms = max(15000, int(timeout_seconds * 1000))

            def make_client():
                if not proxy:
                    options = types.HttpOptions(timeout=timeout_ms)
                else:
                    options = types.HttpOptions(
                        timeout=timeout_ms,
                        client_args={"proxy": proxy},
                        async_client_args={"proxy": proxy},
                    )
                return genai.Client(api_key=key, http_options=options)

            client = self._cached_sdk_client("gemini", key, make_client, variant=str(timeout_ms))
            use_json_mime = format == Format.JSON and spec.supports_json_mode
            config_kwargs: dict[str, Any] = {
                "system_instruction": system_msg or None,
                "max_output_tokens": max_tokens or self.max_tokens,
                "temperature": temperature if temperature is not None else self.temperature,
                "response_mime_type": "application/json" if use_json_mime else "text/plain",
            }
            if thinking and not spec.id.startswith("gemma-"):
                config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=2048)

            try:
                response = client.models.generate_content(
                    model=spec.id,
                    contents=user_msg,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
            except Exception as first_error:
                if "thinking_config" in config_kwargs and "400" in str(first_error):
                    config_kwargs.pop("thinking_config", None)
                    response = client.models.generate_content(
                        model=spec.id,
                        contents=user_msg,
                        config=types.GenerateContentConfig(**config_kwargs),
                    )
                else:
                    raise
            text = getattr(response, "text", None)
            raw = response.model_dump() if hasattr(response, "model_dump") else {"model": spec.id}
            finish_reason = self._finish_reason(raw)
            if not isinstance(text, str) or (not text.strip() and not self._is_truncated(finish_reason)):
                return {"status": "error", "log": {"model": spec.id, "provider": "gemini", "error": "empty_content"}}
        except Exception as error:
            message = str(error)
            status_code = self._extract_status_code(error, message)
            upper = message.upper()
            status = (
                "billing_error" if status_code == 402 else
                "rate_limited" if status_code == 429 or "RESOURCE_EXHAUSTED" in upper else
                "auth_error" if status_code in (401, 403) or "API_KEY_INVALID" in upper else
                "server_error" if status_code in (500, 502, 503, 504) or "UNAVAILABLE" in upper or "DEADLINE_EXCEEDED" in upper else
                "error"
            )
            return {
                "status": status,
                "cooldown_seconds": self.cooldowns.parse_retry_after(getattr(error, "headers", {}) or {}),
                "log": {"model": spec.id, "provider": "gemini", "status_code": status_code, "error": message[:300]},
            }
        return self._format_outcome(spec, text or "", raw, format, finish_reason=finish_reason)

    def _call_cerebras(self, spec: ModelSpec, messages, format, temperature, max_tokens, *, key: Optional[str]) -> dict:
        if not key:
            return {"status": "error", "log": {"model": spec.id, "provider": "cerebras", "error": "missing_api_key"}}
        try:
            from cerebras.cloud.sdk import Cerebras
        except ImportError:
            return {"status": "error", "log": {"model": spec.id, "provider": "cerebras", "error": "cerebras_cloud_sdk not installed"}}
        try:
            proxy = self._provider_proxies("cerebras").get("https") or self._provider_proxies("cerebras").get("http")

            def make_client():
                if not proxy:
                    return Cerebras(api_key=key, max_retries=0)
                from cerebras.cloud.sdk import DefaultHttpxClient
                return Cerebras(api_key=key, max_retries=0, http_client=DefaultHttpxClient(proxy=proxy))

            client = self._cached_sdk_client("cerebras", key, make_client)
            request = {
                "model": spec.id,
                "messages": messages,
                "temperature": temperature if temperature is not None else self.temperature,
                "max_tokens": max_tokens or self.max_tokens,
            }
            if format == Format.JSON and spec.supports_json_mode:
                request["response_format"] = {"type": "json_object"}
            result = client.with_options(timeout=self._effective_timeout()).chat.completions.create(**request)
            text = result.choices[0].message.content
            if not isinstance(text, str) or not text.strip():
                return {"status": "error", "log": {"model": spec.id, "provider": "cerebras", "error": "empty_content"}}
            raw = result.model_dump() if hasattr(result, "model_dump") else {"model": spec.id}
        except Exception as error:
            message = str(error)
            status_code = self._extract_status_code(error, message)
            status = (
                "billing_error" if status_code == 402 else
                "rate_limited" if status_code == 429 else
                "auth_error" if status_code in (401, 403) else
                "server_error" if status_code in (500, 502, 503, 504) else
                "error"
            )
            headers = getattr(getattr(error, "response", None), "headers", {}) or {}
            return {
                "status": status,
                "cooldown_seconds": self.cooldowns.parse_retry_after(headers),
                "log": {"model": spec.id, "provider": "cerebras", "status_code": status_code, "error": message[:300]},
            }
        return self._format_outcome(spec, text, raw, format)

    def _call_copilot(self, spec: ModelSpec, messages, format, temperature, max_tokens, *, key: Optional[str]) -> dict:
        if not key:
            return {"status": "error", "log": {"model": spec.id, "provider": "copilot", "error": "missing_token"}}
        try:
            from copilot import CopilotClient
        except ImportError:
            return {"status": "error", "log": {"model": spec.id, "provider": "copilot", "error": "microsoft-copilot-sdk not installed"}}
        prompt = "\n\n".join(
            f"{message.get('role', 'user').upper()}: {message.get('content', '')}"
            for message in messages
        )
        async def run_request() -> str:
            client = CopilotClient(mode="empty")
            try:
                await asyncio.wait_for(client.start(), timeout=self._effective_timeout())
                session = await asyncio.wait_for(
                    client.create_session(
                        model=spec.id,
                        github={"token": key},
                        tools={"available_tools": []},
                    ),
                    timeout=self._effective_timeout(),
                )
                response = await asyncio.wait_for(
                    session.send_and_wait(prompt), timeout=self._effective_timeout()
                )
                data = getattr(response, "data", None)
                return str(getattr(data, "content", "") or "")
            finally:
                try:
                    await asyncio.wait_for(client.stop(), timeout=5.0)
                except Exception:
                    pass

        try:
            text = asyncio.run(run_request())
            if not text.strip():
                return {"status": "error", "log": {"model": spec.id, "provider": "copilot", "error": "empty_content"}}
        except Exception as error:
            message = str(error)
            status_code = self._extract_status_code(error, message)
            status = (
                "billing_error" if status_code == 402 else
                "rate_limited" if status_code == 429 else
                "auth_error" if status_code in (401, 403) else
                "server_error" if status_code in (500, 502, 503, 504) else
                "error"
            )
            return {
                "status": status,
                "cooldown_seconds": self.cooldowns.parse_retry_after(getattr(error, "headers", {}) or {}),
                "log": {"model": spec.id, "provider": "copilot", "status_code": status_code, "error": message[:300]},
            }
        return self._format_outcome(spec, text, {"sdk": "microsoft-copilot-sdk"}, format)

    @staticmethod
    def _extract_status_code(exc: Exception, msg: str) -> Optional[int]:
        for attr in ("status_code", "code"):
            val = getattr(exc, attr, None)
            if isinstance(val, int):
                return val
        m = re.search(r"\b(401|402|403|404|429|500|502|503|504)\b", msg)
        return int(m.group(1)) if m else None

    def _format_outcome(
        self,
        spec: ModelSpec,
        text: str,
        raw: dict,
        format: Format,
        *,
        finish_reason: Optional[str] = None,
    ) -> dict:
        finish_reason = self._finish_reason(raw, finish_reason)
        if self._is_truncated(finish_reason) or (
            isinstance(raw, dict) and str(raw.get("status") or "").casefold() == "incomplete"
        ):
            return {
                "status": "truncated",
                "text": text,
                "raw_text": text,
                "finish_reason": finish_reason or "incomplete",
                "raw": raw,
                "log": {
                    "model": spec.id,
                    "provider": spec.provider,
                    "tier": spec.tier.value,
                    "status": "truncated",
                    "finish_reason": finish_reason or "incomplete",
                },
            }
        parsed_data = None
        if format == Format.JSON:
            parsed_data = JSONSanitizer.extract_and_parse(text)
            if parsed_data is None:
                return {
                    "status": "json_invalid",
                    "raw_text": text,
                    "log": {
                        "model": spec.id,
                        "provider": spec.provider,
                        "error": "invalid_json",
                        "finish_reason": finish_reason,
                    },
                    "finish_reason": finish_reason,
                }

        code_files = parse_code_files(text)
        return {
            "status": "ok",
            "text": text,
            "data": parsed_data,
            "code_files": code_files,
            "raw": raw,
            "finish_reason": finish_reason,
            "log": {
                "model": spec.id,
                "provider": spec.provider,
                "tier": spec.tier.value,
                "status": "ok",
                "finish_reason": finish_reason,
            },
        }

    def _finalize(
        self, outcome: dict, mode: Mode, spec: ModelSpec, attempts: list[dict]
    ) -> AIResult:
        return AIResult(
            ok=True,
            text=outcome["text"],
            data=outcome.get("data"),
            code_files=outcome.get("code_files"),
            model_used=spec.id,
            provider=spec.provider,
            tier=spec.tier.value,
            attempts=attempts,
            raw_response=outcome.get("raw"),
            finish_reason=outcome.get("finish_reason"),
        )