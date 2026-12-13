from __future__ import annotations

import base64
import binascii
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from starlette.responses import Response

from app.answering import answer_with_evidence
from src.maintidoc_l2.acl import Principal, TokenService, UserDirectory, is_authorized
from src.maintidoc_l2.embeddings import BgeM3Encoder, Siglip2Encoder
from src.maintidoc_l2.retrieval import MultimodalSearch
from src.maintidoc_l2.storage import ObjectStore


ROOT = Path(__file__).resolve().parents[2]
AUTH_SCHEME = HTTPBearer(auto_error=False)
LOGGER = logging.getLogger(__name__)


class LoginRequest(BaseModel):
    utilisateur: str = Field(min_length=1, max_length=80)
    mot_de_passe: str = Field(min_length=1, max_length=512)


class SearchRequest(BaseModel):
    question: str = Field(default="", max_length=4000)
    photo_base64: str | None = None
    photo_media_type: str | None = None
    mode: str = Field(default="multimodal", pattern="^(text_only|multimodal)$")
    limit: int = Field(default=5, ge=1, le=20)


def create_app(
    *,
    directory: UserDirectory | None = None,
    token_service: TokenService | None = None,
) -> FastAPI:
    directory = directory or UserDirectory(ROOT / "config" / "utilisateurs.yaml")
    token_service = token_service or TokenService(directory)
    application = FastAPI(title="MaintiDoc Search API", version="0.2.0")
    application.state.directory = directory
    application.state.token_service = token_service
    application.state.search_engine = None
    application.state.object_store = None

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "maintidoc-l2"}

    @application.post("/auth/token")
    def create_token(body: LoginRequest, request: Request) -> dict[str, str]:
        try:
            token = request.app.state.token_service.issue(
                body.utilisateur,
                body.mot_de_passe,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail="Identifiants invalides.") from exc
        return {"access_token": token, "token_type": "bearer"}

    def current_principal(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(AUTH_SCHEME),
    ) -> Principal:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Authentification requise.")
        principal = request.app.state.token_service.verify(credentials.credentials)
        if principal is None:
            raise HTTPException(status_code=401, detail="Jeton invalide ou expiré.")
        return principal

    @application.post("/search")
    def search(
        body: SearchRequest,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> dict[str, Any]:
        if body.photo_base64 and body.photo_media_type not in {
            "image/jpeg",
            "image/png",
            "image/webp",
        }:
            raise HTTPException(status_code=415, detail="Format photo non pris en charge.")
        photo = None
        if body.photo_base64:
            try:
                photo = base64.b64decode(body.photo_base64, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise HTTPException(status_code=400, detail="Photo base64 invalide.") from exc
            maximum = int(os.getenv("SEARCH_MAX_IMAGE_BYTES", "5000000"))
            if not photo or len(photo) > maximum:
                raise HTTPException(status_code=413, detail="Taille de photo invalide.")
        if not body.question.strip() and photo is None:
            raise HTTPException(status_code=422, detail="Question ou photo requise.")
        engine = request.app.state.search_engine
        if engine is None:
            raise HTTPException(status_code=503, detail="Index de recherche indisponible.")
        try:
            results = engine.search(
                body.question,
                principal,
                photo=photo,
                limit=body.limit,
                mode=body.mode,
            )
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"results": results, "count": len(results)}

    @application.post("/ask")
    def ask(
        body: SearchRequest,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> dict[str, Any]:
        if body.photo_base64 and body.photo_media_type not in {
            "image/jpeg",
            "image/png",
            "image/webp",
        }:
            raise HTTPException(status_code=415, detail="Format photo non pris en charge.")
        photo = None
        if body.photo_base64:
            try:
                photo = base64.b64decode(body.photo_base64, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise HTTPException(status_code=400, detail="Photo base64 invalide.") from exc
            maximum = int(os.getenv("SEARCH_MAX_IMAGE_BYTES", "5000000"))
            if not photo or len(photo) > maximum:
                raise HTTPException(status_code=413, detail="Taille de photo invalide.")
        if not body.question.strip() and photo is None:
            raise HTTPException(status_code=422, detail="Question ou photo requise.")
        engine = request.app.state.search_engine
        if engine is None:
            raise HTTPException(status_code=503, detail="Index de recherche indisponible.")
        try:
            results = engine.search(
                body.question,
                principal,
                photo=photo,
                limit=body.limit,
                mode=body.mode,
            )
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        answer = answer_with_evidence(
            body.question,
            results,
            None,
            image_bytes=photo,
            image_media_type=body.photo_media_type,
        )
        return {**answer, "results": results}

    @application.get("/documents/{document_id}")
    def get_document(
        document_id: str,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> Response:
        from qdrant_client import models

        client = request.app.state.qdrant_client
        if client is None:
            raise HTTPException(status_code=503, detail="Index de recherche indisponible.")
        allowed = MultimodalSearch.access_filter(principal)
        query_filter = models.Filter(
            must=[
                *allowed.must,
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchValue(value=document_id),
                ),
            ]
        )
        points, _ = client.scroll(
            collection_name=os.getenv("QDRANT_COLLECTION", "maintidoc_elements"),
            scroll_filter=query_filter,
            limit=1,
            with_payload=True,
            with_vectors=False,
        )
        if not points or not is_authorized(principal, points[0].payload or {}):
            raise HTTPException(status_code=404, detail="Document introuvable.")
        source_file = (points[0].payload or {}).get("source_file")
        if (
            not isinstance(source_file, str)
            or not source_file.startswith("pdf/")
            or Path(source_file).name != source_file.removeprefix("pdf/")
        ):
            raise HTTPException(status_code=404, detail="Document introuvable.")
        object_store = request.app.state.object_store
        if object_store is None:
            raise HTTPException(status_code=503, detail="Stockage des documents indisponible.")
        try:
            content, content_type = object_store.read(source_file)
        except (OSError, RuntimeError) as exc:
            LOGGER.exception("Source PDF unavailable for document_id=%s", document_id)
            raise HTTPException(status_code=502, detail="Fichier source inaccessible.") from exc
        if content_type.split(";", 1)[0].strip().lower() != "application/pdf":
            raise HTTPException(status_code=415, detail="Type de document invalide.")
        return Response(
            content,
            media_type="application/pdf",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'inline; filename="{Path(source_file).name}"',
            },
        )

    @application.get("/assets/{point_id}")
    def get_asset(
        point_id: str,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> Response:
        from qdrant_client import models

        client = request.app.state.qdrant_client
        if client is None:
            raise HTTPException(status_code=503, detail="Index de recherche indisponible.")
        allowed = MultimodalSearch.access_filter(principal)
        query_filter = models.Filter(
            must=[
                *allowed.must,
                models.HasIdCondition(has_id=[point_id]),
            ]
        )
        points, _ = client.scroll(
            collection_name=os.getenv("QDRANT_COLLECTION", "maintidoc_elements"),
            scroll_filter=query_filter,
            limit=1,
            with_payload=True,
            with_vectors=False,
        )
        if not points or not is_authorized(principal, points[0].payload or {}):
            raise HTTPException(status_code=404, detail="Ressource introuvable.")
        object_key = (points[0].payload or {}).get("object_key")
        if not object_key:
            raise HTTPException(status_code=404, detail="Ressource introuvable.")
        object_store = request.app.state.object_store
        try:
            content, content_type = object_store.read(object_key)
        except (OSError, RuntimeError) as exc:
            LOGGER.exception("Image asset unavailable for point_id=%s", point_id)
            raise HTTPException(status_code=502, detail="Fichier source inaccessible.") from exc
        if content_type not in {"image/png", "image/jpeg", "image/webp"}:
            raise HTTPException(status_code=415, detail="Type de ressource invalide.")
        return Response(content, media_type=content_type, headers={"Cache-Control": "private, no-store"})

    return application


app = create_app()


@lru_cache(maxsize=1)
def get_search_engine() -> tuple[MultimodalSearch, Any, ObjectStore]:
    from qdrant_client import QdrantClient

    url = os.getenv("QDRANT_URL", "http://localhost:6333")
    client = QdrantClient(url=url)
    engine = MultimodalSearch(
        client,
        BgeM3Encoder(),
        Siglip2Encoder(),
        collection_name=os.getenv("QDRANT_COLLECTION", "maintidoc_elements"),
    )
    return engine, client, ObjectStore()


@app.middleware("http")
async def lazy_search_dependencies(request: Request, call_next: Any) -> Any:
    if request.url.path.startswith(("/search", "/assets/", "/documents/")):
        try:
            engine, client, object_store = get_search_engine()
            request.app.state.search_engine = engine
            request.app.state.qdrant_client = client
            request.app.state.object_store = object_store
        except (ImportError, OSError, RuntimeError):
            LOGGER.exception("MaintiDoc search dependencies are unavailable.")
            request.app.state.search_engine = None
            request.app.state.qdrant_client = None
            request.app.state.object_store = None
    return await call_next(request)
