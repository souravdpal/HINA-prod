"""Provider-specific request dispatch and API client behavior."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
from typing import Any, Optional

import requests

from .model_registry import Format, ModelSpec


class ProviderCallsMixin:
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
        if spec.provider == "nvidia":
            return self._call_chat_completions(
                spec,
                messages,
                format,
                temperature,
                max_tokens,
                url=self.NVIDIA_CHAT_URL,
                key=key,
                tools=tools,
                tool_choice=tool_choice,
                thinking=thinking,
            )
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
        thinking: bool = False,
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
        if spec.provider == "nvidia":
            payload["top_p"] = self._env_float("NVIDIA_TOP_P", 0.95, minimum=0.0, maximum=1.0)
            if spec.supports_tools:
                payload["parallel_tool_calls"] = True
            if thinking:
                payload["chat_template_kwargs"] = {
                    "enable_thinking": True,
                    "low_effort": True,
                }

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

    def _nvidia_special_request(
        self,
        url: str,
        *,
        json_payload: Optional[dict[str, Any]] = None,
        files: Optional[dict[str, Any]] = None,
        data: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Call a task-specific NVIDIA endpoint with the shared key/rate-limit policy."""
        pool = self.keypools.get("nvidia")
        if not pool or not len(pool):
            return {"ok": False, "error": "missing_api_key", "provider": "nvidia"}
        with self._provider_cooldown_lock:
            if time.monotonic() < self._provider_cooldown_until.get("nvidia", 0.0):
                return {"ok": False, "error": "provider_cooldown", "provider": "nvidia"}
        semaphore = self._provider_semaphore("nvidia")
        last_error: Optional[dict[str, Any]] = None
        for key in pool.ordered():
            fingerprint = ("nvidia", hashlib.sha256(key.encode("utf-8")).hexdigest())
            if fingerprint in self._invalid_key_fingerprints or not pool.usable(key):
                continue
            if semaphore and not semaphore.acquire(timeout=self.request_timeout):
                return {"ok": False, "error": "request_concurrency_timeout", "provider": "nvidia"}
            try:
                pool.pace(key)
                headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
                session = getattr(self._http_local, "session", None)
                if session is None:
                    session = requests.Session()
                    self._http_local.session = session
                response = session.post(
                    url,
                    headers=headers,
                    json=json_payload,
                    files=files,
                    data=data,
                    timeout=self.request_timeout,
                    proxies=self._provider_proxies("nvidia") or None,
                )
                pool.advance_after(key)
            except (requests.Timeout, requests.ConnectionError) as error:
                last_error = {
                    "ok": False,
                    "error": type(error).__name__,
                    "detail": str(error)[:300],
                    "provider": "nvidia",
                }
                pool.cool(key, 3.0)
                continue
            except requests.RequestException as error:
                return {"ok": False, "error": "request_failed", "detail": str(error)[:300], "provider": "nvidia"}
            finally:
                if semaphore:
                    semaphore.release()

            if response.status_code == 401:
                self._invalid_key_fingerprints.add(fingerprint)
                last_error = {"ok": False, "error": "auth_error", "status_code": response.status_code, "provider": "nvidia"}
                continue
            if response.status_code == 403:
                detail = response.text[:300]
                if any(token in detail.casefold() for token in ("rate", "abuse", "blocked")):
                    cooldown = 60.0
                    with self._provider_cooldown_lock:
                        self._provider_cooldown_until["nvidia"] = time.monotonic() + cooldown
                    pool.cool(key, cooldown)
                return {"ok": False, "error": "auth_error", "status_code": 403, "detail": detail, "provider": "nvidia"}
            if response.status_code == 429:
                cooldown = self.cooldowns.parse_retry_after(dict(response.headers))
                detail = response.text[:300]
                if "quota" in detail.casefold() or "insufficient_quota" in detail.casefold():
                    cooldown = max(cooldown, 3600.0)
                    with self._provider_cooldown_lock:
                        self._provider_cooldown_until["nvidia"] = time.monotonic() + cooldown
                pool.cool(key, cooldown)
                last_error = {
                    "ok": False, "error": "rate_limited", "status_code": 429,
                    "cooldown_seconds": cooldown, "detail": detail, "provider": "nvidia",
                }
                # NIM throttle may be account-wide. Avoid trying aliases for the
                # same account; a later caller can use the jittered key cooldown.
                return last_error
            if response.status_code >= 400:
                return {
                    "ok": False,
                    "error": "http_error",
                    "status_code": response.status_code,
                    "detail": response.text[:500],
                    "provider": "nvidia",
                }
            try:
                return {"ok": True, "data": response.json(), "provider": "nvidia"}
            except (ValueError, requests.exceptions.JSONDecodeError):
                return {"ok": False, "error": "invalid_json_response", "provider": "nvidia"}
        return last_error or {"ok": False, "error": "no_usable_api_key", "provider": "nvidia"}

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

            client = self._cached_sdk_client("gemini", key, make_client, variant=proxy or "")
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

            client = self._cached_sdk_client("cerebras", key, make_client, variant=proxy or "")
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
