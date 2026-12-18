from __future__ import annotations

import base64
import binascii
import logging
import os
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import File, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import Response

from app.auth import hash_password
from app.answering import answer_with_evidence
from app.request_guard import RequestGuardMiddleware
from app.settings import settings as app_settings
from app.vlm import VLMProviderError, build_vlm_provider
from src.maintidoc_l2.auth_store import L2AccountStore
from src.maintidoc_l2.acl import (
    Principal,
    TokenService,
    UserDirectory,
    allowed_groups,
    is_authorized,
)
from src.maintidoc_l2.agent import LangChainOllamaAnswerProvider
from src.maintidoc_l2.embeddings import BgeM3Encoder, MultilingualClipEncoder
from src.maintidoc_l2.ingestion import extract_uploaded_pdf, index_elements
from src.maintidoc_l2.ocr import RapidOCREngine
from src.maintidoc_l2.pgvector_search import PgVectorSearch
from src.maintidoc_l2.storage import MetadataStore, ObjectStore


ROOT = Path(__file__).resolve().parents[2]
AUTH_SCHEME = HTTPBearer(auto_error=False)
LOGGER = logging.getLogger(__name__)
MAX_PDF_UPLOAD_BYTES = 20_000_000


class LoginRequest(BaseModel):
    utilisateur: str = Field(min_length=1, max_length=128)
    mot_de_passe: str = Field(min_length=1, max_length=512)


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    utilisateur: str = Field(
        min_length=3,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._@+-]{2,127}$",
    )
    mot_de_passe: str = Field(min_length=12, max_length=256)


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
    account_store: L2AccountStore | None = None,
) -> FastAPI:
    directory = directory or UserDirectory(ROOT / "config" / "utilisateurs.yaml")
    if account_store is None and token_service is not None:
        account_store = token_service.account_store
    account_store = account_store or L2AccountStore(ROOT / app_settings.auth_database_path)
    token_service = token_service or TokenService(
        directory,
        account_store=account_store,
    )
    token_service.set_account_store(account_store)
    application = FastAPI(title="MaintiDoc Search API", version="0.2.0")
    application.add_middleware(
        RequestGuardMiddleware,
        max_request_bytes=app_settings.max_request_bytes,
        rate_limit_requests=app_settings.rate_limit_requests,
        rate_limit_window_seconds=app_settings.rate_limit_window_seconds,
    )
    application.state.directory = directory
    application.state.token_service = token_service
    application.state.account_store = account_store
    application.state.search_engine = None
    application.state.object_store = None
    application.state.metadata_store = None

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

    @application.post("/auth/register", status_code=201)
    def register(body: RegistrationRequest, request: Request) -> dict[str, str]:
        service: TokenService = request.app.state.token_service
        if len(service.secret) < 32:
            raise HTTPException(
                status_code=503,
                detail="L'authentification n'est pas configurée.",
            )
        if service.has_user(body.utilisateur):
            raise HTTPException(status_code=409, detail="Cet identifiant existe déjà.")
        account = service.create_account(
            body.utilisateur,
            hash_password(body.mot_de_passe),
        )
        if account is None:
            raise HTTPException(status_code=409, detail="Cet identifiant existe déjà.")
        token = service.issue(account.user_id, body.mot_de_passe)
        return {
            "access_token": token,
            "token_type": "bearer",
            "user_id": account.user_id,
        }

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

    @application.get("/auth/me")
    def current_user(
        principal: Principal = Depends(current_principal),
    ) -> dict[str, Any]:
        return {
            "user_id": principal.user_id,
            "groups": sorted(principal.groups),
        }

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
        try:
            answer_provider = _configured_answer_provider(engine, principal)
            answer = answer_with_evidence(
                body.question,
                results,
                answer_provider,
                image_bytes=photo,
                image_media_type=body.photo_media_type,
            )
        except VLMProviderError as exc:
            raise HTTPException(
                status_code=502,
                detail="Le modèle local Ollama n'a pas pu produire une réponse valide.",
            ) from exc
        return {**answer, "results": results}

    @application.post("/documents/upload")
    def upload_document(
        file: UploadFile = File(...),
        principal: Principal = Depends(current_principal),
    ) -> dict[str, Any]:
        if file.content_type != "application/pdf":
            raise HTTPException(status_code=415, detail="Seuls les fichiers PDF sont acceptés.")
        content = file.file.read(MAX_PDF_UPLOAD_BYTES + 1)
        if not content or len(content) > MAX_PDF_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Le PDF est vide ou dépasse 20 Mo.")
        try:
            import pymupdf

            with pymupdf.open(stream=content, filetype="pdf") as pdf:
                page_count = len(pdf)
            if not 1 <= page_count <= 100:
                raise ValueError("Le PDF doit contenir entre 1 et 100 pages.")
            document_id = f"upload_{uuid.uuid4().hex}"
            elements = extract_uploaded_pdf(
                content,
                document_id,
                sorted(principal.groups),
                RapidOCREngine(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        try:
            engine, object_store = get_search_engine()
            object_store.put(
                f"pdf/{document_id}.pdf",
                content,
                "application/pdf",
            )
            text_encoder = engine.text_encoder
            image_encoder = engine.image_encoder
            indexed = index_elements(
                elements,
                text_encoder=text_encoder,
                image_encoder=image_encoder,
                qdrant_client=None,
                metadata_store=engine.metadata_store,
                object_store=object_store,
                collection_name=os.getenv(
                    "QDRANT_COLLECTION",
                    "maintidoc_elements",
                ),
                replace_collection=False,
            )
        except (OSError, RuntimeError) as exc:
            LOGGER.exception("PDF indexing failed for document_id=%s", document_id)
            raise HTTPException(status_code=502, detail="L'indexation du PDF a échoué.") from exc
        return {
            "document_id": document_id,
            "pages": page_count,
            "elements_indexed": indexed,
            "status": "indexed",
        }

    @application.get("/documents/{document_id}")
    def get_document(
        document_id: str,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> Response:
        metadata_store = request.app.state.metadata_store or MetadataStore()
        source = metadata_store.get_authorized_source(
            document_id,
            allowed_groups(principal),
        )
        if source is None:
            raise HTTPException(status_code=404, detail="Document introuvable.")
        source_file = source.get("source_file")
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
        metadata_store = request.app.state.metadata_store or MetadataStore()
        asset = metadata_store.get_authorized_asset(
            point_id,
            allowed_groups(principal),
        )
        if asset is None:
            raise HTTPException(status_code=404, detail="Ressource introuvable.")
        object_key = asset.get("object_key")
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
def get_search_engine() -> tuple[PgVectorSearch, Any, ObjectStore]:
    text_encoder = BgeM3Encoder()
    image_encoder = MultilingualClipEncoder()
    engine = PgVectorSearch(
        MetadataStore(),
        text_encoder,
        image_encoder,
    )
    return engine, ObjectStore()


@lru_cache(maxsize=1)
def _configured_answer_provider(
    search_engine: PgVectorSearch,
    principal: Principal,
) -> Any:
    provider_values = (
        app_settings.vlm_api_base_url,
        app_settings.vlm_model,
        app_settings.vlm_api_key,
    )
    limits = (
        app_settings.vlm_max_image_bytes,
        app_settings.vlm_max_context_chars,
        app_settings.vlm_max_output_tokens,
    )
    if not any(value.strip() for value in provider_values) and not any(
        value is not None for value in limits
    ):
        if os.getenv("OLLAMA_ENABLED", "true").lower() not in {"1", "true", "yes"}:
            return None
        return LangChainOllamaAnswerProvider(search_engine, principal)
    try:
        return build_vlm_provider(app_settings)
    except ValueError as exc:
        raise HTTPException(
            status_code=503,
            detail="La configuration Ollama/VLM est incomplète ou invalide.",
        ) from exc


@app.middleware("http")
async def lazy_search_dependencies(request: Request, call_next: Any) -> Any:
    if request.url.path.startswith(
        ("/search", "/assets/", "/documents/", "/ask")
    ):
        try:
            engine, object_store = get_search_engine()
            request.app.state.search_engine = engine
            request.app.state.object_store = object_store
        except (ImportError, OSError, RuntimeError):
            LOGGER.exception("MaintiDoc search dependencies are unavailable.")
            request.app.state.search_engine = None
            request.app.state.object_store = None
    return await call_next(request)
