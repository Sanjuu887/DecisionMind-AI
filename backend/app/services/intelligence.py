from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings

logger = logging.getLogger("decisionmind.intelligence")


class InferenceUnavailableError(RuntimeError):
    pass


class InferenceError(RuntimeError):
    pass


class ProviderInterface(ABC):
    @abstractmethod
    async def status(self) -> dict[str, object]: ...

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        *,
        temperature: float,
        max_tokens: int,
        response_schema: dict[str, object] | None = None,
    ) -> str: ...

    @abstractmethod
    async def embed(self, text: str) -> list[float]: ...


class OllamaProvider(ProviderInterface):
    def __init__(self, settings: Settings) -> None:
        self.base_url = str(settings.ollama_url).rstrip("/")
        self.model = settings.ollama_model
        self.embedding_model = settings.ollama_embedding_model
        self.timeout = settings.ollama_timeout_seconds

    async def status(self) -> dict[str, object]:
        try:
            async with httpx.AsyncClient(timeout=min(self.timeout, 10)) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise InferenceUnavailableError("Ollama is unavailable") from exc
        models = payload.get("models", []) if isinstance(payload, dict) else []
        names: set[str] = set()
        for model in models:
            if not isinstance(model, dict):
                continue
            name = model.get("name")
            if isinstance(name, str):
                names.add(name)
                names.add(name.split(":", 1)[0])
        return {
            "provider": "ollama",
            "available": True,
            "model": self.model,
            "model_available": self.model in names,
            "embedding_model": self.embedding_model,
            "embedding_model_available": self.embedding_model in names,
        }

    async def generate(
        self,
        prompt: str,
        *,
        temperature: float,
        max_tokens: int,
        response_schema: dict[str, object] | None = None,
    ) -> str:
        body: dict[str, object] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if response_schema is not None:
            body["format"] = response_schema
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
                    json=body,
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.TimeoutException as exc:
            raise InferenceUnavailableError("Ollama inference timed out") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise InferenceError("Ollama inference failed") from exc
        text = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise InferenceError("Ollama returned an empty response")
        return text

    async def embed(self, text: str) -> list[float]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": self.embedding_model, "prompt": text},
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.TimeoutException as exc:
            raise InferenceUnavailableError("Ollama embedding timed out") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise InferenceError("BGE-M3 embedding generation failed") from exc
        embedding = payload.get("embedding") if isinstance(payload, dict) else None
        if not isinstance(embedding, list) or not embedding:
            raise InferenceError("BGE-M3 returned an invalid embedding")
        if not all(isinstance(value, (int, float)) for value in embedding):
            raise InferenceError("BGE-M3 returned an invalid embedding")
        return [float(value) for value in embedding]


class InferenceService:
    def __init__(self, provider: ProviderInterface, settings: Settings) -> None:
        self.provider = provider
        self.temperature = settings.ollama_temperature
        self.max_tokens = settings.ollama_max_tokens
        self.semaphore = asyncio.Semaphore(settings.ollama_max_concurrency)

    async def status(self) -> dict[str, object]:
        try:
            return await self.provider.status()
        except InferenceUnavailableError as exc:
            return {"provider": "ollama", "available": False, "reason": str(exc)}

    async def generate_structured(
        self,
        prompt: str,
        output_model: type[BaseModel],
    ) -> BaseModel:
        schema = output_model.model_json_schema()
        async with self.semaphore:
            text = await self.provider.generate(
                prompt,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                response_schema=schema,
            )
        try:
            payload = json.loads(text)
            return output_model.model_validate(payload)
        except json.JSONDecodeError as exc:
            raise InferenceError("Inference did not return valid JSON") from exc
        except ValidationError as exc:
            raise InferenceError("Inference output failed Pydantic validation") from exc

    async def embed(self, text: str) -> list[float]:
        async with self.semaphore:
            return await self.provider.embed(text)
