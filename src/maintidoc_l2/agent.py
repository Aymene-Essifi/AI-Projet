from __future__ import annotations

import base64
import os
from typing import Any

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from ollama import ResponseError

from app.answering import _GeneratedAnswer
from app.vlm import VLMProviderError, VLMRequest


class LangChainOllamaAnswerProvider:
    """Rédige une réponse structurée avec un modèle local servi par Ollama.

    Le modèle ne dispose d'aucun outil : la recherche, les droits et les citations
    sont gérés par le code. qwen2.5vl ne prend d'ailleurs pas en charge les appels
    d'outils dans Ollama.
    """

    def __init__(
        self,
        *,
        model_name: str | None = None,
        base_url: str | None = None,
        chat_model: Any | None = None,
    ) -> None:
        self.model = model_name or os.getenv("OLLAMA_MODEL") or "qwen2.5vl:3b"
        self._chat_model = chat_model or ChatOllama(
            model=self.model,
            base_url=base_url
            or os.getenv("OLLAMA_BASE_URL")
            or "http://localhost:11434",
            temperature=0,
            # Le décodage est contraint par le schéma, puis revalidé par Pydantic.
            format=_GeneratedAnswer.model_json_schema(),
            num_ctx=int(os.getenv("OLLAMA_NUM_CTX") or 4096),
            num_predict=int(os.getenv("OLLAMA_NUM_PREDICT") or 512),
            client_kwargs={
                "timeout": float(os.getenv("OLLAMA_TIMEOUT_SECONDS") or 170)
            },
        )

    def complete(self, request: VLMRequest) -> str:
        content: str | list[dict[str, Any]] = request.user_prompt
        if request.image_bytes is not None:
            encoded = base64.b64encode(request.image_bytes).decode("ascii")
            content = [
                {"type": "text", "text": request.user_prompt},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{request.image_media_type};base64,{encoded}"
                    },
                },
            ]
        try:
            message = self._chat_model.invoke(
                [
                    SystemMessage(content=request.system_prompt),
                    HumanMessage(content=content),
                ]
            )
        except (ConnectionError, httpx.HTTPError, ResponseError) as exc:
            raise VLMProviderError("The local Ollama model is unavailable.") from exc
        if not isinstance(message.content, str) or not message.content.strip():
            raise VLMProviderError("The local Ollama model returned no text.")
        return message.content
