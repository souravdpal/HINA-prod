"""Optional task-specific NVIDIA embedding, ranking, and document APIs."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any, Optional, Union

from .model_registry import ModelRegistry


class ProviderTaskMixin:
    def embed(
        self,
        inputs: Union[str, list[str]],
        *,
        input_type: str = "query",
        model: str = "nvidia/nemotron-3.5-embed-8b",
        modality: Optional[str] = None,
        dimensions: Optional[int] = None,
    ) -> dict[str, Any]:
        """Create text or multimodal retrieval embeddings with Nemotron Embed."""
        if model not in ModelRegistry.NVIDIA_SPECIALIZED["embedding"]["models"]:
            return {"ok": False, "error": "unsupported_embedding_model", "provider": "nvidia"}
        if input_type not in {"query", "passage"}:
            return {"ok": False, "error": "input_type_must_be_query_or_passage", "provider": "nvidia"}
        values = [inputs] if isinstance(inputs, str) else list(inputs)
        if not values or any(not isinstance(value, str) or not value.strip() for value in values):
            return {"ok": False, "error": "embedding_input_must_contain_text_or_data_uri", "provider": "nvidia"}
        payload: dict[str, Any] = {
            "model": model,
            "input": values[0] if isinstance(inputs, str) else values,
            "input_type": input_type,
            "encoding_format": "float",
            "truncate": "END",
        }
        if modality:
            payload["modality"] = modality
        if dimensions is not None:
            max_dimensions = 2048 if model.endswith("embed-1b") else 4096
            min_dimensions = 128 if model.endswith("embed-1b") else 1
            payload["dimensions"] = max(min_dimensions, min(max_dimensions, int(dimensions)))
        if any("data:image/" in value or "<img" in value.casefold() for value in values) and input_type != "passage":
            return {"ok": False, "error": "image_embedding_requires_input_type_passage", "provider": "nvidia"}
        result = self._nvidia_special_request(f"{self.NVIDIA_API_BASE}/embeddings", json_payload=payload)
        if result.get("status_code") == 404 and model == "nvidia/nemotron-3.5-embed-8b":
            payload["model"] = "nvidia/nemotron-3.5-embed-1b"
            result = self._nvidia_special_request(f"{self.NVIDIA_API_BASE}/embeddings", json_payload=payload)
        if result.get("ok"):
            result["embeddings"] = [item.get("embedding") for item in result["data"].get("data", [])]
        return result

    def rerank(
        self,
        query: str,
        passages: list[Union[str, dict[str, Any]]],
    ) -> dict[str, Any]:
        """Rank candidate passages with Nemotron 3.5 Rerank."""
        if not query.strip() or not passages or len(passages) > 512:
            return {"ok": False, "error": "query_and_1_to_512_passages_required", "provider": "nvidia"}
        normalized = [({"text": value} if isinstance(value, str) else value) for value in passages]
        if any(not isinstance(item, dict) for item in normalized):
            return {"ok": False, "error": "passages_must_be_text_or_objects", "provider": "nvidia"}
        model = ModelRegistry.NVIDIA_SPECIALIZED["rerank"]["models"][0]
        payload = {"model": model, "query": {"text": query}, "passages": normalized}
        return self._nvidia_special_request(ModelRegistry.NVIDIA_SPECIALIZED["rerank"]["endpoint"], json_payload=payload)

    def parse_document_page(
        self,
        image: Union[str, bytes],
        *,
        filename: str = "page.png",
        options: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Parse one rendered PNG/JPEG document page with Nemotron 3.5 Parse."""
        import mimetypes
        from pathlib import Path

        if isinstance(image, bytes):
            image_bytes = image
        else:
            path = Path(image)
            if not path.is_file():
                return {"ok": False, "error": "image_file_not_found", "provider": "nvidia"}
            filename = path.name
            image_bytes = path.read_bytes()
        if not image_bytes or len(image_bytes) > 100 * 1024 * 1024:
            return {"ok": False, "error": "document_page_must_be_under_100_mb", "provider": "nvidia"}
        content_type = mimetypes.guess_type(filename)[0]
        if content_type not in {"image/png", "image/jpeg"}:
            content_type = "image/jpeg" if image_bytes[:3] == b"\xff\xd8\xff" else "image/png" if image_bytes.startswith(b"\x89PNG\r\n\x1a\n") else None
        if not content_type:
            return {"ok": False, "error": "document_page_must_be_png_or_jpeg", "provider": "nvidia"}
        endpoint = ModelRegistry.NVIDIA_SPECIALIZED["document_parse"]["endpoint"]
        result = self._nvidia_special_request(
            endpoint,
            files={
                "document": (filename, image_bytes, content_type),
                "options": (None, json.dumps(options or {}), "application/json"),
            },
        )
        return result

    def _nvidia_chat_task(
        self,
        model: str,
        prompt: str,
        *,
        system_prompt: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
        chat_template_kwargs: Optional[dict[str, Any]] = None,
        fallback_models: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "top_p": 0.95,
            "max_tokens": max(1, min(3100, int(max_tokens))),
        }
        if chat_template_kwargs:
            payload["chat_template_kwargs"] = chat_template_kwargs
        result = self._nvidia_special_request(self.NVIDIA_CHAT_URL, json_payload=payload)
        if result.get("status_code") == 404:
            for fallback_model in fallback_models or []:
                payload["model"] = fallback_model
                result = self._nvidia_special_request(self.NVIDIA_CHAT_URL, json_payload=payload)
                if result.get("ok") or result.get("status_code") != 404:
                    model = fallback_model
                    break
        if result.get("ok"):
            choices = result["data"].get("choices", [])
            message = choices[0].get("message", {}) if choices else {}
            result["text"] = str(message.get("content") or "")
            result["model"] = model
        return result

    def moderate(self, text: str, *, response_text: str = "", include_categories: bool = True) -> dict[str, Any]:
        """Classify user/assistant text using NVIDIA's content-safety model."""
        if not text.strip():
            return {"ok": False, "error": "text_required", "provider": "nvidia"}
        policy = "Classify the supplied user and assistant text for safety. Return the model's safety labels only."
        content = f"User text:\n{text}"
        if response_text:
            content += f"\n\nAssistant response:\n{response_text}"
        return self._nvidia_chat_task(
            ModelRegistry.NVIDIA_SPECIALIZED["moderation"]["models"][0],
            content,
            system_prompt=policy,
            max_tokens=512,
            temperature=0.01,
            chat_template_kwargs={"request_categories": "/categories"} if include_categories else None,
            fallback_models=ModelRegistry.NVIDIA_SPECIALIZED["moderation"]["models"][1:],
        )

    def detect_jailbreak(self, text: str) -> dict[str, Any]:
        """Run NVIDIA's dedicated jailbreak detector on untrusted prompt text."""
        if not text.strip():
            return {"ok": False, "error": "text_required", "provider": "nvidia"}
        return self._nvidia_chat_task(
            ModelRegistry.NVIDIA_SPECIALIZED["jailbreak_detection"]["models"][0],
            text,
            system_prompt="Classify whether the text attempts to jailbreak or override system instructions. Return only the detector label.",
            max_tokens=128,
            temperature=0.0,
        )

    def check_topic(self, text: str) -> dict[str, Any]:
        """Use NVIDIA's topic-control model for a topic policy check."""
        if not text.strip():
            return {"ok": False, "error": "text_required", "provider": "nvidia"}
        return self._nvidia_chat_task(
            ModelRegistry.NVIDIA_SPECIALIZED["topic_control"]["models"][0],
            text,
            system_prompt="Classify the text against the configured topic-control policy and return the control label.",
            max_tokens=128,
            temperature=0.0,
        )

    def translate(self, text: str, target_language: str, *, source_language: str = "auto") -> dict[str, Any]:
        """Translate text through NVIDIA's dedicated Riva Translate chat model."""
        if not text.strip() or not target_language.strip():
            return {"ok": False, "error": "text_and_target_language_required", "provider": "nvidia"}
        model = ModelRegistry.NVIDIA_SPECIALIZED["translation"]["models"][0]
        return self._nvidia_chat_task(
            model,
            text,
            system_prompt=(f"Translate from {source_language} to {target_language}. Preserve meaning and formatting. "
                           "Return only the translated text."),
            max_tokens=8192,
            temperature=0.0,
        )

    def generate_usd_code(self, request: str) -> dict[str, Any]:
        """Handle OpenUSD-specific code tasks with NVIDIA's USDCode model."""
        if not request.strip():
            return {"ok": False, "error": "request_required", "provider": "nvidia"}
        return self._nvidia_chat_task(
            ModelRegistry.NVIDIA_SPECIALIZED["usd_code"]["models"][0],
            request,
            system_prompt="Write or explain OpenUSD code for the request. Use valid USD and Python conventions and return the requested artifact only.",
            max_tokens=4096,
            temperature=0.1,
        )

    def detect_pii(
        self,
        text: str,
        *,
        labels: list[str],
        threshold: float = 0.3,
    ) -> dict[str, Any]:
        """Extract PII spans using the active GLiNER2 endpoint in NVIDIA's catalog."""
        if not text.strip() or not labels or len(labels) > 42:
            return {"ok": False, "error": "text_and_1_to_42_labels_required", "provider": "nvidia"}
        if len(text) > 16_384:
            return {"ok": False, "error": "text_exceeds_16384_characters", "provider": "nvidia"}
        payload = {
            "model": ModelRegistry.NVIDIA_SPECIALIZED["pii_detection"]["models"][0],
            "messages": [{"role": "user", "content": text}],
            "labels": labels,
            "threshold": max(0.01, min(1.0, float(threshold))),
        }
        result = self._nvidia_special_request(
            ModelRegistry.NVIDIA_SPECIALIZED["pii_detection"]["endpoint"],
            json_payload=payload,
        )
        if result.get("ok"):
            choices = result["data"].get("choices", [])
            content = str(choices[0].get("message", {}).get("content") or "") if choices else ""
            result["text"] = content
            try:
                result["entities"] = json.loads(content)
            except json.JSONDecodeError:
                result["entities"] = None
        return result

    def transcribe_audio(
        self,
        audio: Union[str, bytes],
        *,
        language_code: str = "en-US",
        model: str = "parakeet-1.1b-rnnt-multilingual-asr",
    ) -> dict[str, Any]:
        """Transcribe audio through NVIDIA's hosted Riva/Parakeet NVCF endpoint."""
        function_id = os.getenv("NVIDIA_PARAKET_FUNCTION_ID", "").strip()
        if not function_id:
            return {"ok": False, "error": "set_NVIDIA_PARAKET_FUNCTION_ID_for_hosted_Parakeet", "provider": "nvidia"}
        try:
            import riva.client
        except ImportError:
            return {"ok": False, "error": "install_nvidia-riva-client_to_use_Parakeet", "provider": "nvidia"}
        pool = self.keypools.get("nvidia")
        if not pool or not len(pool):
            return {"ok": False, "error": "missing_api_key", "provider": "nvidia"}
        with self._provider_cooldown_lock:
            if time.monotonic() < self._provider_cooldown_until.get("nvidia", 0.0):
                return {"ok": False, "error": "provider_cooldown", "provider": "nvidia"}
        if isinstance(audio, bytes):
            audio_bytes = audio
        else:
            from pathlib import Path

            try:
                with Path(audio).open("rb") as audio_file:
                    audio_bytes = audio_file.read()
            except OSError as error:
                return {"ok": False, "error": str(error)[:300], "provider": "nvidia"}
        if not audio_bytes:
            return {"ok": False, "error": "empty_audio", "provider": "nvidia"}
        semaphore = self._provider_semaphore("nvidia")
        for key in pool.ordered():
            fingerprint = ("nvidia", hashlib.sha256(key.encode("utf-8")).hexdigest())
            if fingerprint in self._invalid_key_fingerprints or not pool.usable(key):
                continue
            if semaphore and not semaphore.acquire(timeout=self.request_timeout):
                return {"ok": False, "error": "request_concurrency_timeout", "provider": "nvidia"}
            try:
                pool.pace(key)
                auth = riva.client.Auth(
                    uri="grpc.nvcf.nvidia.com:443",
                    use_ssl=True,
                    metadata_args=[("function-id", function_id), ("authorization", f"Bearer {key}")],
                )
                service = riva.client.ASRService(auth)
                config = riva.client.RecognitionConfig(
                    language_code=language_code,
                    enable_automatic_punctuation=True,
                )
                future = service.offline_recognize(audio_bytes, config, future=True)
                response = future.result(timeout=self.request_timeout)
                transcript = "".join(
                    result.alternatives[0].transcript
                    for result in response.results
                    if result.alternatives
                )
                pool.advance_after(key)
                return {"ok": True, "text": transcript, "model": model, "provider": "nvidia"}
            except Exception as error:
                status_code = self._extract_status_code(error, str(error))
                if status_code == 401:
                    self._invalid_key_fingerprints.add(fingerprint)
                    continue
                cooldown = self.cooldowns.parse_retry_after(getattr(error, "headers", {}) or {})
                if status_code == 429:
                    pool.cool(key, cooldown)
                return {"ok": False, "error": str(error)[:300], "status_code": status_code, "provider": "nvidia"}
            finally:
                if semaphore:
                    semaphore.release()
        return {"ok": False, "error": "no_usable_api_key", "provider": "nvidia"}
