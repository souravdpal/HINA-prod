"""
ai_registry.py — Multi-Provider Tiered AI Model Registry & Caller
===================================================================

A single-file orchestration layer across THREE active providers
(verified against live provider docs as of November 2026; GitHub Models
was permanently retired on 2026-07-30 and removed):

    groq        (env keys: api1, api2, api3, api4, api5)
    gemini      (env keys: gem1, gem2)                -> google-genai SDK
    sambanova   (env keys: nova1, nova2)               -> OpenAI-compatible REST
    open_ai     (env key: open_ai)                     -> OpenAI Responses API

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

Failover priority (IMPORTANT, per spec)
----------------------------------------
    1) Change MODEL first (walk the tier's model list, possibly across
       providers) before ever touching API keys.
    2) Only once EVERY model in the candidate list has been tried and
       failed/rate-limited do we rotate to the next API key (for providers
       that have more than one key) and run the whole candidate list again.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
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
    Mode.COMPLEX: [Tier.PRO],
    Mode.CODE: [Tier.MID, Tier.PRO],
    Mode.CODE_FILES: [Tier.MID, Tier.PRO],
    Mode.AGENT: [Tier.MID, Tier.PRO],
    Mode.SUMMARIZER: [Tier.LOW, Tier.MID],
    Mode.HUMAN: [Tier.LOW],
    Mode.COMMAND: [Tier.LOW],
}

PROVIDER_ORDER: list[str] = ["open_ai", "groq", "gemini", "sambanova"]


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
    notes: str = ""


class ModelRegistry:
    """
    PROVIDERS[provider_name][tier] -> list[str] of model ids (best first).
    MODELS[model_id] -> ModelSpec (flattened lookup so picking a model id
    always tells you the provider + tier too).
    """

    PROVIDERS: dict[str, dict[Tier, list[str]]] = {
        "open_ai": {
            Tier.PRO: [
                "gpt-5.5",
                "gpt-5.5-pro",
                "gpt-5.4",
                "gpt-5.4-pro",
                "gpt-5.4-mini",
                "gpt-6-astra",
                "gpt-6.1-sol",
                "gpt-6-sol",
                "gpt-6.2-astra",
                "gpt-6.2-sol",
                "gpt-6.1-terra",
                "gpt-5.6-sol",
                "gpt-5.6-terra",
                "gpt-5.3-codex",
                "gpt-5.2",
                "gpt-5.2-pro",
                "gpt-5.1",
                "gpt-5",
                "gpt-5-pro",
                "o3",
                "o3-pro",
                "gpt-4.1",
            ],
            Tier.MID: [
                "gpt-6-luna",
                "gpt-6.1-sol-ultrafast",
                "gpt-5.6-luna",
                "gpt-5.4-mini",
                "gpt-5.4-nano",
                "gpt-4.1",
                "gpt-4.1-mini",
                "gpt-5-mini",
                "gpt-4.1-mini",
                "gpt-5-nano",
                "gpt-5.2",
                "gpt-5.1",
            ],
            Tier.LOW: [
                "gpt-5-nano",
                "gpt-4.1-mini",
                "gpt-4o-mini",
                "gpt-5-chat-latest",
                "gpt-5.4-nano",
                "gpt-4.1-mini",
                "gpt-4o-mini",
                "gpt-4.1",
            ],
        },
        "groq": {
            Tier.PRO: [
                "openai/gpt-oss-120b",
                "llama-3.3-70b-versatile",
            ],
            Tier.MID: [],
            Tier.LOW: [
                "llama-3.1-8b-instant",
                "openai/gpt-oss-20b",
            ],
        },
        "gemini": {
            Tier.PRO: [],
            Tier.MID: [
                "gemini-3.8-flash",
                "gemini-3.6-flash",
            ],
            Tier.LOW: [
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
            ],
        },
        "sambanova": {
            Tier.PRO: [],
            Tier.MID: [
                "gpt-oss-120b",
                "MiniMax-M2.7",
            ],
            Tier.LOW: [
                "gemma-4-31B-it",
            ],
        },
    }

    MODELS: dict[str, ModelSpec] = {}

    @classmethod
    def _build(cls):
        if cls.MODELS:
            return
        json_native = {
            "gpt-5.5",
            "gpt-5.5-pro",
            "gpt-5.4",
            "gpt-5.4-pro",
            "gpt-5.4-mini",
            "gpt-5.4-nano",
            "gpt-6-luna",
            "gpt-6-astra",
            "gpt-6.1-sol",
            "gpt-6.1-sol-ultrafast",
            "gpt-6-sol",
            "gpt-6.2-astra",
            "gpt-6.2-sol",
            "gpt-6.1-terra",
            "gpt-5.6-sol",
            "gpt-5.6-terra",
            "gpt-5.6-luna",
            "gpt-5.3-codex",
            "gpt-5.2",
            "gpt-5.2-pro",
            "gpt-5.1",
            "gpt-5",
            "gpt-5-pro",
            "gpt-5-mini",
            "gpt-5-nano",
            "gpt-4.1",
            "gpt-4.1-mini",
            "gpt-4o-mini",
            "gpt-5-chat-latest",
            "o3",
            "openai/gpt-oss-120b",
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "openai/gpt-oss-20b",
            "gpt-oss-120b",
        }
        for provider, tiers in cls.PROVIDERS.items():
            for tier, ids in tiers.items():
                for mid in ids:
                    cls.MODELS[mid] = ModelSpec(
                        id=mid,
                        provider=provider,
                        tier=tier,
                        supports_json_mode=mid in json_native,
                        good_for_code=tier in (Tier.MID, Tier.PRO),
                    )

    @classmethod
    def candidates(cls, mode: Mode) -> list[ModelSpec]:
        cls._build()
        out: list[ModelSpec] = []
        seen: set[str] = set()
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
                    if mid in seen:
                        continue
                    seen.add(mid)
                    out.append(cls.MODELS[mid])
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
    """Round-robin key rotator reading numbered env vars, e.g. api1..api5."""

    def __init__(self, prefix: str, count: int = 5, extra_first: Optional[str] = None):
        keys: list[str] = []
        if extra_first:
            keys.append(extra_first)
        for i in range(1, count + 1):
            v = os.environ.get(f"{prefix}{i}")
            if v and v.strip():
                keys.append(v.strip())
        self.keys = keys
        self.idx = 0
        self._lock = threading.Lock()

    def current(self) -> Optional[str]:
        with self._lock:
            return self.keys[self.idx] if self.keys else None

    def rotate(self):
        with self._lock:
            if self.keys:
                self.idx = (self.idx + 1) % len(self.keys)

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


# --------------------------------------------------------------------------- #
# AICaller
# --------------------------------------------------------------------------- #

class AICaller:
    GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
    SAMBANOVA_URL = "https://api.sambanova.ai/v1/chat/completions"
    OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"

    def __init__(
        self,
        temperature: float = 0.4,
        max_tokens: int = 4096,
        request_timeout: int = 60,
    ):
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.request_timeout = request_timeout
        try:
            self.max_attempts = min(20, max(1, int(os.getenv("AI_MAX_MODEL_ATTEMPTS", "12"))))
        except ValueError:
            self.max_attempts = 12
        try:
            self.max_key_passes = min(3, max(1, int(os.getenv("AI_MAX_KEY_PASSES", "2"))))
        except ValueError:
            self.max_key_passes = 2

        self.keypools: dict[str, Any] = {
            "groq": KeyPool("api", count=5),
            "gemini": KeyPool("gem", count=2),
            "sambanova": KeyPool("nova", count=2),
            "open_ai": KeyPool("open_ai", count=0, extra_first=os.environ.get("open_ai")),
        }
        logger.info(
            "Provider API key counts: %s",
            {provider: len(pool) for provider, pool in self.keypools.items()},
        )
        self.cooldowns = CooldownTracker()
        self._invalid_key_fingerprints: set[tuple[str, str]] = set()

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

        candidates = ModelRegistry.candidates(mode)
        attempts: list[dict] = []
        last_failure_reason: Optional[str] = None
        invalid_key_fingerprints = self._invalid_key_fingerprints

        max_key_passes = min(
            max((len(p) for p in self.keypools.values() if len(p) > 0), default=1),
            self.max_key_passes,
        )
        attempt_budget_used = 0
        missing_key_providers: set[str] = set()

        def record_attempt(spec: ModelSpec, outcome: dict) -> None:
            nonlocal attempt_budget_used
            attempt_log = outcome.get("log", {})
            attempts.append(attempt_log)
            if outcome.get("status") == "ok":
                return

            logger.warning("attempt failed: %s", attempt_log)
            detail = str(attempt_log.get("body") or attempt_log.get("error") or "").lower()
            status_code = attempt_log.get("status_code")
            quota_exhausted = "insufficient_quota" in detail

            if outcome.get("status") == "rate_limited":
                cooldown = outcome.get("cooldown_seconds", 5.0)
                self.cooldowns.mark(spec.id, cooldown)
                if quota_exhausted:
                    return

            invalid_model = (
                status_code == 404
                or status_code == 400
                and "model" in detail
                and any(phrase in detail for phrase in (
                    "not found",
                    "does not exist",
                    "not available",
                    "unsupported",
                    "invalid model",
                ))
            )
            if invalid_model:
                self.cooldowns.mark(spec.id, 3600.0)
                return

            attempt_budget_used += 1

        for key_pass in range(max_key_passes):
            if attempt_budget_used >= self.max_attempts:
                break
            if key_pass > 0:
                for pool in self.keypools.values():
                    pool.rotate()
                logger.info("All models exhausted — rotating API keys (pass %d)", key_pass + 1)

            configured_fingerprints = {
                (provider, hashlib.sha256(key.encode("utf-8")).hexdigest())
                for provider, pool in self.keypools.items()
                for key in pool.keys
            }
            if configured_fingerprints and configured_fingerprints.issubset(invalid_key_fingerprints):
                last_failure_reason = "all configured API keys were rejected"
                break

            for spec in candidates:
                if attempt_budget_used >= self.max_attempts:
                    break
                if self.cooldowns.is_cooling(spec.id):
                    continue

                pool = self.keypools.get(spec.provider)
                if not pool or not pool.current():
                    if spec.provider not in missing_key_providers:
                        logger.warning(
                            "No API key configured for provider '%s'; skipping its models.",
                            spec.provider,
                        )
                        missing_key_providers.add(spec.provider)
                    continue

                key = pool.current()
                key_fingerprint = (spec.provider, hashlib.sha256(key.encode("utf-8")).hexdigest())
                if key_fingerprint in invalid_key_fingerprints:
                    continue

                outcome = self._dispatch(spec, messages, format, temperature, max_tokens)
                record_attempt(spec, outcome)

                if outcome["status"] == "ok":
                    return self._finalize(outcome, mode, spec, attempts)

                last_failure_reason = outcome["log"].get("error") or str(outcome["log"])

                if outcome["status"] == "rate_limited":
                    continue

                if outcome["status"] == "auth_error":
                    auth_log = outcome.get("log", {})
                    auth_detail = str(auth_log.get("body") or auth_log.get("error") or "").lower()
                    status_code = auth_log.get("status_code")
                    credential_rejected = (
                        status_code == 401
                        or "invalid_api_key" in auth_detail
                        or "incorrect api key" in auth_detail
                        or "api_key_invalid" in auth_detail
                    )
                    if credential_rejected:
                        invalid_key_fingerprints.add(key_fingerprint)
                        logger.warning("Skipping a rejected %s API key for the remaining model attempts.", spec.provider)
                        continue
                    continue

                if outcome["status"] == "json_invalid":
                    if attempt_budget_used >= self.max_attempts:
                        continue
                    retry_messages = messages + [
                        {"role": "assistant", "content": outcome.get("raw_text", "")},
                        {
                            "role": "user",
                            "content": "That was not valid JSON. Return ONLY valid JSON, nothing else.",
                        },
                    ]
                    retry_outcome = self._dispatch(
                        spec, retry_messages, format, temperature, max_tokens
                    )
                    record_attempt(spec, retry_outcome)
                    if retry_outcome["status"] == "ok":
                        return self._finalize(retry_outcome, mode, spec, attempts)
                    last_failure_reason = retry_outcome["log"].get("error") or last_failure_reason
                    continue

                continue

        detail = f" ({last_failure_reason})" if last_failure_reason else ""
        return AIResult(
            ok=False,
            error=f"All provider/model/key combinations failed for this mode.{detail}",
            attempts=attempts,
        )

    # ------------------------------------------------------------------ #
    # Dispatch
    # ------------------------------------------------------------------ #

    def _dispatch(self, spec: ModelSpec, messages, format, temperature, max_tokens) -> dict:
        if spec.provider == "open_ai":
            return self._call_openai_responses(
                spec,
                messages,
                format,
                temperature,
                max_tokens,
                key=self.keypools["open_ai"].current(),
            )
        if spec.provider == "groq":
            return self._call_openai_style(
                spec,
                messages,
                format,
                temperature,
                max_tokens,
                url=self.GROQ_URL,
                key=self.keypools["groq"].current(),
            )
        if spec.provider == "sambanova":
            return self._call_openai_style(
                spec,
                messages,
                format,
                temperature,
                max_tokens,
                url=self.SAMBANOVA_URL,
                key=self.keypools["sambanova"].current(),
            )
        if spec.provider == "gemini":
            return self._call_gemini(spec, messages, format, temperature, max_tokens)

        return {
            "status": "error",
            "log": {"model": spec.id, "provider": spec.provider, "error": "unknown_provider"},
        }

    def _call_openai_responses(
        self,
        spec: ModelSpec,
        messages,
        format,
        temperature,
        max_tokens,
        *,
        key: Optional[str],
    ) -> dict:
        if not key:
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "missing_api_key"},
            }

        instructions = "\n\n".join(
            str(message.get("content", ""))
            for message in messages
            if isinstance(message, dict) and message.get("role") == "system"
        )
        input_items = [
            {
                "role": message.get("role", "user"),
                "content": str(message.get("content", "")),
            }
            for message in messages
            if isinstance(message, dict) and message.get("role") != "system"
        ]

        payload: dict[str, Any] = {
            "model": spec.id,
            "input": input_items,
            "instructions": instructions,
            "max_output_tokens": max_tokens or self.max_tokens,
            "store": True,
        }
        if format == Format.JSON:
            payload["text"] = {"format": {"type": "json_object"}}

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

        try:
            resp = requests.post(
                self.OPENAI_RESPONSES_URL,
                headers=headers,
                json=payload,
                timeout=self.request_timeout,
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

        text = data.get("output_text")
        if not isinstance(text, str) or not text.strip():
            parts: list[str] = []
            for item in data.get("output", []) if isinstance(data, dict) else []:
                if not isinstance(item, dict):
                    continue
                for content in item.get("content", []) if isinstance(item.get("content"), list) else []:
                    if isinstance(content, dict) and content.get("type") in ("output_text", "text"):
                        value = content.get("text")
                        if isinstance(value, str):
                            parts.append(value)
            text = "".join(parts)

        if not text.strip():
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "empty_content"},
            }

        return self._format_outcome(spec, text, data, format)

    def _call_openai_style(
        self,
        spec: ModelSpec,
        messages,
        format,
        temperature,
        max_tokens,
        *,
        url: str,
        key: Optional[str],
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
            "max_tokens": max_tokens or self.max_tokens,
        }
        if format == Format.JSON and spec.supports_json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

        try:
            resp = requests.post(
                url, headers=headers, json=payload, timeout=self.request_timeout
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
            message = data["choices"][0]["message"]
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

        if not text.strip():
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": spec.provider, "error": "empty_content"},
            }

        return self._format_outcome(spec, text, data, format)

    def _call_gemini(
        self, spec: ModelSpec, messages, format, temperature, max_tokens, _retry: int = 0
    ) -> dict:
        try:
            from google import genai
        except ImportError:
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": "gemini", "error": "google-genai not installed"},
            }

        key = self.keypools["gemini"].current()
        if not key:
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": "gemini", "error": "no api key configured"},
            }

        system_msg = "\n".join(m["content"] for m in messages if m["role"] == "system")
        user_msg = "\n".join(m["content"] for m in messages if m["role"] != "system")
        full_input = (system_msg + "\n\n" + user_msg).strip()

        try:
            client = genai.Client(api_key=key)
            interaction = client.interactions.create(model=spec.id, input=full_input)
            text = getattr(interaction, "output_text", None)
            if not text or not str(text).strip():
                return {
                    "status": "error",
                    "log": {"model": spec.id, "provider": "gemini", "error": "empty response"},
                }
        except Exception as e:
            msg = str(e)
            status_code = self._extract_status_code(e, msg)

            if status_code == 429 or "RESOURCE_EXHAUSTED" in msg.upper():
                return {
                    "status": "rate_limited",
                    "cooldown_seconds": 5.0,
                    "log": {
                        "model": spec.id,
                        "provider": "gemini",
                        "status_code": status_code,
                        "error": msg[:300],
                    },
                }
            if status_code in (401, 403) or "PERMISSION_DENIED" in msg.upper() or "API_KEY_INVALID" in msg.upper():
                return {
                    "status": "auth_error",
                    "log": {
                        "model": spec.id,
                        "provider": "gemini",
                        "status_code": status_code,
                        "error": msg[:300],
                    },
                }
            if status_code in (500, 502, 503, 504) or "DEADLINE_EXCEEDED" in msg.upper() or "UNAVAILABLE" in msg.upper():
                if _retry < 1:
                    time.sleep(1.5)
                    return self._call_gemini(
                        spec, messages, format, temperature, max_tokens, _retry=_retry + 1
                    )
                return {
                    "status": "server_error",
                    "cooldown_seconds": 3.0,
                    "log": {
                        "model": spec.id,
                        "provider": "gemini",
                        "status_code": status_code,
                        "error": msg[:300],
                    },
                }
            return {
                "status": "error",
                "log": {"model": spec.id, "provider": "gemini", "error": msg[:300]},
            }

        return self._format_outcome(spec, str(text), {"raw": "gemini interaction"}, format)

    @staticmethod
    def _extract_status_code(exc: Exception, msg: str) -> Optional[int]:
        for attr in ("status_code", "code"):
            val = getattr(exc, attr, None)
            if isinstance(val, int):
                return val
        m = re.search(r"\b(401|403|404|429|500|502|503|504)\b", msg)
        return int(m.group(1)) if m else None

    def _format_outcome(self, spec: ModelSpec, text: str, raw: dict, format: Format) -> dict:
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
                    },
                }

        code_files = parse_code_files(text)
        return {
            "status": "ok",
            "text": text,
            "data": parsed_data,
            "code_files": code_files,
            "raw": raw,
            "log": {
                "model": spec.id,
                "provider": spec.provider,
                "tier": spec.tier.value,
                "status": "ok",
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
        )
