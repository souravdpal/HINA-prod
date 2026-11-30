"""Model metadata, task tiers, and provider fallback order."""
from __future__ import annotations

import dataclasses
from enum import Enum
from typing import Optional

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

NVIDIA_MODE_TIER_ORDER: dict[Mode, list[Tier]] = {
    Mode.COMPLEX: [Tier.PRO, Tier.MID, Tier.LOW],
    Mode.CODE: [Tier.MID, Tier.PRO, Tier.LOW],
    Mode.CODE_FILES: [Tier.MID, Tier.PRO, Tier.LOW],
    Mode.AGENT: [Tier.MID, Tier.PRO, Tier.LOW],
    Mode.SUMMARIZER: [Tier.LOW, Tier.MID],
    Mode.HUMAN: [Tier.LOW, Tier.MID, Tier.PRO],
    Mode.COMMAND: [Tier.LOW, Tier.MID],
}

PROVIDER_ORDER: list[str] = ["nvidia", "groq", "gemini", "sambanova", "cerebras", "copilot"]

@dataclasses.dataclass
class ModelSpec:
    id: str
    provider: str
    tier: Tier
    supports_json_mode: bool = False
    good_for_code: bool = False
    supports_chat: bool = True
    supports_vision: bool = False
    supports_tools: bool = True
    specialized_task: Optional[str] = None
    notes: str = ""
    max_output_tokens: int = 8192

class ModelRegistry:
    """
    PROVIDERS[provider_name][tier] -> list[str] of model ids (best first).
    MODELS[(provider, model_id)] -> ModelSpec; model ids may overlap between
    providers, so provider identity is part of the registry key.
    """

    MODELS: dict[tuple[str, str], ModelSpec] = {}

    GROQ_SPECIAL = {
        "canopylabs/orpheus-arabic-saudi",
        "canopylabs/orpheus-v1-english",
        "meta-llama/llama-prompt-guard-2-22m",
        "meta-llama/llama-prompt-guard-2-86m",
    }

    NVIDIA_SPECIALIZED = {
        "embedding": {
            "models": ["nvidia/nemotron-3.5-embed-8b", "nvidia/nemotron-3.5-embed-1b"],
            "endpoint": "https://integrate.api.nvidia.com/v1/embeddings",
        },
        "rerank": {
            "models": ["nvidia/nemotron-3.5-rerank-8b"],
            "endpoint": "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking",
        },
        "document_parse": {
            "models": ["nvidia/nemotron-3.5-parse"],
            "endpoint": "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-parse/parse",
        },
        "moderation": {
            "models": [
                "nvidia/nemotron-3.5-content-safety",
                "nvidia/nemotron-content-safety-reasoning-4b",
                "nvidia/llama-3.1-nemoguard-8b-content-safety",
                "nvidia/llama-3.1-nemotron-safety-guard-8b-v3",
            ],
            "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        },
        "topic_control": {
            "models": ["nvidia/llama-3.1-nemoguard-8b-topic-control"],
            "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        },
        "jailbreak_detection": {
            "models": ["nvidia/nemoguard-jailbreak-detect"],
            "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        },
        "translation": {
            "models": ["nvidia/riva-translate-4b-instruct-v2"],
            "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        },
        "usd_code": {
            "models": ["nvidia/usdcode"],
            "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        },
        "pii_detection": {
            "models": ["fastino/gliner2-pii"],
            "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        },
        "transcription": {
            "models": ["nvidia/parakeet-1.1b-rnnt-multilingual-asr"],
            "endpoint": "grpc.nvcf.nvidia.com:443",
            "function_id_env": "NVIDIA_PARAKET_FUNCTION_ID",
        },
        "self_hosted_transcription": {
            "models": ["nvidia/nemotron-transcribe"],
            "endpoint": None,
            "self_hosted_only": True,
        },
    }

    MODEL_OPTIONS = {
        ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"): {
            "supports_vision": True,
            "max_output_tokens": 16384,
            "notes": "Multimodal reasoning, coding, and tool use.",
        },
        ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b"): {
            "max_output_tokens": 16384,
            "notes": "High-capability reasoning and coding.",
        },
        ("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b"): {
            "max_output_tokens": 8192,
            "notes": "Fast agent and tool-calling model.",
        },
        ("nvidia", "nvidia/nemotron-3.5-bolt-e4b"): {
            "max_output_tokens": 8192,
            "notes": "Lightweight chat and routing model.",
        },
        ("gemini", "gemini-4-hydrogen"): {"supports_vision": True},
        ("gemini", "gemini-3.8-flash"): {"supports_vision": True},
        ("gemini", "gemini-3.6-flash"): {"supports_vision": True},
        ("gemini", "gemini-3.5-flash-lite"): {"supports_vision": True},
        ("gemini", "gemini-3.1-flash-lite"): {"supports_vision": True},
    }

    PROVIDERS: dict[str, dict[Tier, list[str]]] = {
        "nvidia": {
            Tier.PRO: [
                "nvidia/nemotron-3.5-super-vl-120b-a12b",
                "nvidia/nemotron-3-ultra-550b-a55b",
            ],
            Tier.MID: [
                "nvidia/nemotron-3.5-lightning-30b-a3b",
            ],
            Tier.LOW: [
                "nvidia/nemotron-3.5-bolt-e4b",
            ],
        },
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
                    options = cls.MODEL_OPTIONS.get((provider, mid), {})
                    cls.MODELS.setdefault((provider, mid), ModelSpec(
                        id=mid,
                        provider=provider,
                        tier=tier,
                        supports_json_mode=mid in json_native,
                        good_for_code=tier in (Tier.MID, Tier.PRO),
                        supports_chat=not special_groq,
                        supports_vision=bool(options.get("supports_vision", False)),
                        supports_tools=bool(options.get("supports_tools", True)),
                        specialized_task=options.get("specialized_task"),
                        notes=str(options.get("notes", "")),
                        max_output_tokens=int(options.get("max_output_tokens", output_limits.get((provider, mid), 8192))),
                    ))

    @classmethod
    def candidates(cls, mode: Mode) -> list[ModelSpec]:
        cls._build()
        out: list[ModelSpec] = []
        seen: set[tuple[str, str]] = set()
        for tier in NVIDIA_MODE_TIER_ORDER.get(mode, MODE_TIER_ORDER.get(mode, [Tier.LOW])):
            for mid in cls.PROVIDERS.get("nvidia", {}).get(tier, []):
                key = ("nvidia", mid)
                spec = cls.MODELS[key]
                if key not in seen and spec.supports_chat and not spec.specialized_task:
                    seen.add(key)
                    out.append(spec)
        for tier in MODE_TIER_ORDER.get(mode, [Tier.LOW]):
            provider_models = {
                provider: cls.PROVIDERS.get(provider, {}).get(tier, [])
                for provider in PROVIDER_ORDER if provider != "nvidia"
            }
            max_models = max((len(models) for models in provider_models.values()), default=0)
            for model_index in range(max_models):
                for provider in PROVIDER_ORDER:
                    if provider == "nvidia":
                        continue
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

    @classmethod
    def vision_candidates(cls) -> list[ModelSpec]:
        cls._build()
        return [spec for spec in cls.MODELS.values() if spec.supports_chat and spec.supports_vision]

NVIDIA_SPECIALIZED_MODELS = ModelRegistry.NVIDIA_SPECIALIZED