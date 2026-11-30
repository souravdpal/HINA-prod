"""
ai_registry.py — Multi-Provider Tiered AI Model Registry & Caller
===================================================================

A single-file orchestration layer across configured providers:

    groq        (api1..api6 / GROQ_API_KEY)
    gemini      (gem1..gem6 / GEMINI_API_KEY)          -> google-genai SDK
    sambanova   (nova1..nova2 / SAMBANOVA_API_KEY)      -> chat completions
    cerebras    (cb1..cb5 / CEREBRAS_API_KEY)           -> Cerebras SDK
    nvidia      (nv_api / NVIDIA_API_KEY)               -> NVIDIA NIM OpenAI-compatible API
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
    Mode.SUMMARIZER   -> LOW tier first, falls back to MID
    Mode.CODE /
    Mode.CODE_FILES   -> MID tier first, falls back to PRO
    Mode.AGENT        -> MID tier first, falls back to PRO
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

from .json_sanitizer import JSONSanitizer
from .model_registry import (
    NVIDIA_MODE_TIER_ORDER, NVIDIA_SPECIALIZED_MODELS, PROVIDER_ORDER,
    MODE_TIER_ORDER, Format, Mode, ModelRegistry, ModelSpec, Tier,
)
from .provider_calls import ProviderCallsMixin
from .provider_tasks import ProviderTaskMixin
from .prompt_utils import (
    _json_instruction, build_code_files_instruction, build_injections_block,
    parse_code_files, shape_system_prompt,
)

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


# NVIDIA model order is tuned per task: high-capability models lead coding,
# complex reasoning, and normal chat; fast/light models lead agent loops and
# formatting-only calls.


# --------------------------------------------------------------------------- #
# Model spec + the tiered registry
# --------------------------------------------------------------------------- #

@dataclasses.dataclass


# --------------------------------------------------------------------------- #
# Cooldown tracker
# --------------------------------------------------------------------------- #

class CooldownTracker:
    def __init__(self):
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def mark(self, model_id: str, seconds: float):
        duration = max(float(seconds), 0.5)
        duration += random.uniform(0.05, min(1.0, duration * 0.1))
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

class AICaller(ProviderCallsMixin, ProviderTaskMixin):
    GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
    SAMBANOVA_URL = "https://api.sambanova.ai/v1/chat/completions"
    NVIDIA_CHAT_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
    NVIDIA_API_BASE = "https://integrate.api.nvidia.com/v1"
    NVIDIA_RETRIEVAL_BASE = "https://ai.api.nvidia.com/v1/retrieval/nvidia"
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
            "nvidia": KeyPool(
                ["NVIDIA_API_KEY", "nv_api", "NVIDIA_KEY", "nvidia_api_key"],
                self._env_float("NVIDIA_MIN_REQUEST_INTERVAL", 1.5, minimum=0.0, maximum=10.0),
            ),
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
        nvidia_concurrency = self._env_int("NVIDIA_MAX_CONCURRENT_REQUESTS", 1, minimum=1, maximum=2)
        self._provider_semaphores = {
            "nvidia": threading.BoundedSemaphore(nvidia_concurrency),
        }
        logger.info("NVIDIA request concurrency cap: %d", nvidia_concurrency)
        self._preflight_sdks()
        self._sdk_clients: dict[tuple[str, str], Any] = {}
        self._sdk_client_lock = threading.Lock()
        self._http_local = threading.local()

    @staticmethod
    def _env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
        try:
            return max(minimum, min(maximum, int(os.getenv(name, str(default)))))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _env_float(name: str, default: float, *, minimum: float, maximum: float) -> float:
        try:
            return max(minimum, min(maximum, float(os.getenv(name, str(default)))))
        except (TypeError, ValueError):
            return default

    def _provider_semaphore(self, provider: str) -> Optional[threading.BoundedSemaphore]:
        return self._provider_semaphores.get(provider)

    @staticmethod
    def _normalize_image_urls(image_urls: list[str]) -> list[str]:
        clean: list[str] = []
        for value in image_urls[:8]:
            if not isinstance(value, str):
                continue
            url = value.strip()
            if url.startswith("data:image/") and ";base64," in url:
                clean.append(url)
                continue
            try:
                parsed = urlsplit(url)
            except ValueError:
                continue
            if parsed.scheme.lower() == "https" and parsed.netloc and not parsed.username and not parsed.password:
                clean.append(url)
        return clean

    @staticmethod
    def _messages_with_images(messages: list[dict], image_urls: list[str]) -> list[dict]:
        with_images = [dict(message) for message in messages]
        if not with_images:
            return with_images
        user_index = next(
            (index for index in range(len(with_images) - 1, -1, -1) if with_images[index].get("role") == "user"),
            None,
        )
        if user_index is None:
            return with_images
        text = with_images[user_index].get("content", "")
        parts = [{"type": "text", "text": str(text)}]
        parts.extend({"type": "image_url", "image_url": {"url": url}} for url in image_urls)
        with_images[user_index]["content"] = parts
        return with_images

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
        image_urls: Optional[list[str]] = None,
    ) -> AIResult:
        system_prompt = shape_system_prompt(prompt, mode)
        if format == Format.JSON:
            system_prompt += _json_instruction(json_schema_hint)

        injections = build_injections_block(memory, agent_injection, retry_injection)
        user_content = query + (("\n\n" + injections) if injections else "")

        clean_image_urls = self._normalize_image_urls(image_urls or [])
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        normalized_tools = [t for t in (tools or []) if isinstance(t, dict)] or None
        normalized_tool_choice = tool_choice
        if not normalized_tools:
            normalized_tool_choice = None
        elif normalized_tool_choice == "none":
            normalized_tool_choice = "auto"

        candidates = ModelRegistry.vision_candidates() if clean_image_urls else ModelRegistry.candidates(mode)
        attempts: list[dict] = []
        last_failure_reason: Optional[str] = None
        invalid_key_fingerprints = self._invalid_key_fingerprints
        attempt_budget_used = 0
        provider_cooldowns: dict[str, float] = {}
        provider_rate_limit_counts: dict[str, int] = {}
        tried_keys: dict[str, set[str]] = {}
        effective_budget = max(self.max_call_seconds, 75) if mode in (Mode.CODE, Mode.CODE_FILES) else self.max_call_seconds
        deadline = time.monotonic() + effective_budget
        prompt_chars = len(system_prompt) + len(user_content)
        logger.debug("AI call mode=%s est_tokens=%d", mode.value, prompt_chars // 4)
        self._http_local.deadline = deadline
        self._http_local.request_timeout = max(self.request_timeout, 30) if mode in (Mode.CODE, Mode.CODE_FILES) else self.request_timeout

        def call_model(spec: ModelSpec, request_messages: list[dict], key: str) -> dict:
            nonlocal attempt_budget_used, last_failure_reason
            pool = self.keypools[spec.provider]
            semaphore = self._provider_semaphore(spec.provider)
            remaining = deadline - time.monotonic()
            if semaphore and (remaining <= 0 or not semaphore.acquire(timeout=remaining)):
                return {"status": "budget_exhausted", "log": {"model": spec.id, "provider": spec.provider}}
            try:
                pool.pace(key)
            except Exception:
                if semaphore:
                    semaphore.release()
                raise
            if time.monotonic() >= deadline:
                if semaphore:
                    semaphore.release()
                return {"status": "budget_exhausted", "log": {"model": spec.id, "provider": spec.provider}}
            attempt_budget_used += 1
            requested_tokens = max_tokens or self.max_tokens
            model_limit = max(256, int(spec.max_output_tokens or self.max_tokens))
            effective_tokens = max(256, min(int(requested_tokens), model_limit))
            try:
                outcome = self._dispatch(
                    spec,
                    request_messages,
                    format,
                    temperature,
                    effective_tokens,
                    key=key,
                    thinking=thinking,
                    tools=normalized_tools if spec.supports_tools else None,
                    tool_choice=normalized_tool_choice if spec.supports_tools else None,
                )
            finally:
                if semaphore:
                    semaphore.release()
            raw_log = outcome.get("log", {})
            status_code = raw_log.get("status_code")
            detail = str(raw_log.get("body") or raw_log.get("error") or "").lower()
            is_tool_choice_error = "tool_use_failed" in detail or "tool choice" in detail or "tool_choice" in detail
            if status_code == 413 and effective_tokens > 256:
                # Keep the complete user request and evidence, but reduce the
                # requested completion once when a provider rejects the body
                # as too large. If that also fails, normal provider fallback
                # continues and the model is cooled for this prompt size.
                smaller_completion = max(256, min(2048, effective_tokens // 2))
                outcome = self._dispatch(
                    spec,
                    request_messages,
                    format,
                    temperature,
                    smaller_completion,
                    key=key,
                    thinking=thinking,
                    tools=normalized_tools if spec.supports_tools else None,
                    tool_choice=normalized_tool_choice if spec.supports_tools else None,
                )
                raw_log = outcome.get("log", {})
                status_code = raw_log.get("status_code")
                detail = str(raw_log.get("body") or raw_log.get("error") or "").lower()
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
                pool.cool(key, 120.0)
                self.cooldowns.mark(model_key, 120.0)
                logger.warning(
                    "Billing/quota error (HTTP 402) on %s:%s; cooling down and falling back.",
                    spec.provider,
                    spec.id,
                )
            elif status_code == 400 and ("tool_use_failed" in detail or "tool choice" in detail or "tool_choice" in detail):
                self.cooldowns.mark(model_key, 120.0)
            invalid_model = status_code in {404, 410} or (
                status_code == 400 and "model" in detail and any(phrase in detail for phrase in (
                    "not found", "does not exist", "not available", "unsupported", "invalid model"
                ))
            )
            if invalid_model:
                # A 410 explicitly means NVIDIA retired the hosted endpoint. Keep
                # it out of future fallbacks for a month; 404 may be transiently
                # caused by account/model visibility and gets a shorter cooldown.
                self.cooldowns.mark(model_key, 30 * 24 * 60 * 60 if status_code == 410 else 3600.0)
            elif outcome.get("status") == "rate_limited":
                exhausted = "quota" in detail or "insufficient_quota" in detail
                if spec.provider == "nvidia":
                    rate_count = provider_rate_limit_counts.get("nvidia", 0) + 1
                    provider_rate_limit_counts["nvidia"] = rate_count
                    # A single NIM 429 may be specific to one model queue. Give
                    # one alternate model a chance; a second 429 is treated as
                    # an account/provider throttle and all NVIDIA models are
                    # skipped for this call.
                    if exhausted or rate_count >= 2:
                        cooldown = max(60.0, float(outcome.get("cooldown_seconds", 5.0)))
                        provider_cooldowns["nvidia"] = time.monotonic() + cooldown
                        with self._provider_cooldown_lock:
                            self._provider_cooldown_until["nvidia"] = time.monotonic() + cooldown
                        pool.cool(key, cooldown)
                        tried_keys.setdefault("nvidia", set()).add(hashlib.sha256(key.encode("utf-8")).hexdigest())
                    else:
                        self.cooldowns.mark(model_key, outcome.get("cooldown_seconds", 5.0))
                else:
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
            if clean_image_urls and not spec.supports_vision:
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

                request_messages = messages
                if clean_image_urls:
                    request_messages = self._messages_with_images(messages, clean_image_urls)
                outcome = call_model(spec, request_messages, key)
                pool.advance_after(key)
                if outcome["status"] in {"ok", "truncated"}:
                    outcome = self._continue_truncated(
                        spec=spec,
                        messages=request_messages,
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
                    if spec.provider != "nvidia" or time.monotonic() < provider_cooldowns.get("nvidia", 0.0):
                        tried_keys[spec.provider].add(fingerprint)
                    if time.monotonic() < provider_cooldowns.get(spec.provider, 0.0):
                        break
                    continue

                if outcome["status"] == "json_invalid" and attempt_budget_used < self.max_attempts:
                    retry_messages = request_messages + [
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
