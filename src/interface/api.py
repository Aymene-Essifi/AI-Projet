from __future__ import annotations

import base64
import binascii
import io
import logging
import os
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import File, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import Response

from app.auth import hash_password
from app.request_guard import RequestGuardMiddleware
from app.settings import settings as app_settings
from src.acces.acl import Principal, TokenService, UserDirectory, allowed_groups
from src.acces.auth_store import L2AccountStore
from src.agent.graphe import AgentMaintiDoc
from src.ingestion.extraction import extract_uploaded_pdf, index_elements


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


class DecisionTicket(BaseModel):
    """Contenu exact affiché à l'utilisateur au moment de son choix."""

    model_config = ConfigDict(extra="forbid")

    approuve: bool
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=4000)


def _photo(body: SearchRequest) -> bytes | None:
    if not body.photo_base64:
        if not body.question.strip():
            raise HTTPException(status_code=422, detail="Question ou photo requise.")
        return None
    if body.photo_media_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="Format photo non pris en charge.")
    try:
        photo = base64.b64decode(body.photo_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(status_code=400, detail="Photo base64 invalide.") from exc
    if not photo or len(photo) > int(os.getenv("SEARCH_MAX_IMAGE_BYTES") or 5_000_000):
        raise HTTPException(status_code=413, detail="Taille de photo invalide.")
    try:
        with Image.open(io.BytesIO(photo)) as image:
            if image.width * image.height > 40_000_000:
                raise HTTPException(status_code=413, detail="Image trop grande.")
            image.verify()
    except (OSError, SyntaxError) as exc:
        raise HTTPException(status_code=400, detail="Photo illisible.") from exc
    return photo


def _sans_groupes(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in s.items() if k != "access_groups"} for s in sources]


def _vue(etat: dict[str, Any]) -> dict[str, Any]:
    """Ce que l'interface reçoit : réponse, sources et déroulé, sans donnée interne."""
    return {
        **etat["reponse"],
        "demande_id": etat["demande_id"],
        "results": _sans_groupes(etat["sources"]),
        "execution": {
            "etapes": etat["etapes"],
            "appels_mcp": etat["appels_mcp"],
            "appels_modele": etat["appels_modele"],
            "duree_s": etat["duree_s"],
        },
    }


def create_app(
    *,
    directory: UserDirectory | None = None,
    token_service: TokenService | None = None,
    account_store: L2AccountStore | None = None,
    demarrage: Any | None = None,
) -> FastAPI:
    directory = directory or UserDirectory(ROOT / "config" / "utilisateurs.yaml")
    if account_store is None and token_service is not None:
        account_store = token_service.account_store
    account_store = account_store or L2AccountStore(
        ROOT / (os.getenv("AUTH_DATABASE_PATH") or "data/auth.sqlite3")
    )
    token_service = token_service or TokenService(
        directory,
        account_store=account_store,
    )
    token_service.set_account_store(account_store)
    application = FastAPI(title="MaintiDoc API", version="0.3.0", lifespan=demarrage)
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
    application.state.moteur = None
    application.state.agent = None
    application.state.suivi = None
    # Une génération à la fois : le modèle local occupe tout le processeur.
    verrou_modele = threading.Lock()
    application.state.object_store = None
    application.state.metadata_store = None

    @application.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "maintidoc-l2",
            "agent": "pret" if application.state.agent else "chargement",
        }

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
        photo = _photo(body)
        engine = request.app.state.search_engine
        if engine is None:
            raise HTTPException(status_code=503, detail="Index de recherche indisponible.")
        try:
            results = engine.search(
                body.question, principal, photo=photo, limit=body.limit, mode=body.mode
            )
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"results": _sans_groupes(results), "count": len(results)}

    def agent_pret(request: Request) -> AgentMaintiDoc:
        if request.app.state.agent is None:
            raise HTTPException(
                status_code=503, detail="L'assistant est en cours de chargement."
            )
        return request.app.state.agent

    @application.post("/ask")
    def ask(
        body: SearchRequest,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> dict[str, Any]:
        photo = _photo(body)
        agent = agent_pret(request)
        with verrou_modele:
            etat = agent.demander(
                body.question, principal, photo=photo, mode_recherche=body.mode
            )
        if request.app.state.suivi:
            request.app.state.suivi.enregistrer(etat)
        return _vue(etat)

    @application.post("/tickets/{demande_id}/decision")
    def decide_ticket(
        demande_id: str,
        body: DecisionTicket,
        request: Request,
        principal: Principal = Depends(current_principal),
    ) -> dict[str, Any]:
        try:
            etat = agent_pret(request).decider(
                demande_id,
                principal,
                approuve=body.approuve,
                title=body.title,
                description=body.description,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Demande introuvable.") from exc
        if request.app.state.suivi:
            request.app.state.suivi.enregistrer(etat, evenement="decision")
        return _vue(etat)

    @application.post("/documents/upload")
    def upload_document(
        request: Request,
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
                agent_pret(request).ocr,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        try:
            moteur = request.app.state.moteur
            moteur.fichiers.put(f"pdf/{document_id}.pdf", content, "application/pdf")
            indexed = index_elements(
                elements,
                text_encoder=moteur.encodeur_texte,
                image_encoder=moteur.encodeur_image,
                qdrant_client=moteur.client,
                metadata_store=moteur.metadonnees,
                object_store=moteur.fichiers,
                collection_name=moteur.collection,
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
        metadata_store = request.app.state.metadata_store
        if metadata_store is None:
            raise HTTPException(status_code=503, detail="Stockage indisponible.")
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
        metadata_store = request.app.state.metadata_store
        if metadata_store is None:
            raise HTTPException(status_code=503, detail="Stockage indisponible.")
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


def _charger(application: FastAPI) -> None:
    """Charge les modèles hors de la requête ; /health indique l'avancement."""
    from src.agent.budgets import charger_budgets
    from src.agent.client_mcp import ClientMCP
    from src.agent.suivi import SuiviMLflow
    from src.generation.modele import ModeleLocal
    from src.ingestion.ocr import RapidOCREngine
    from src.recherche.moteur import creer_moteur

    try:
        budgets = charger_budgets()
        moteur = creer_moteur()
        modele = ModeleLocal(budgets)
        etat = application.state
        etat.moteur = moteur
        etat.search_engine = moteur.recherche
        etat.metadata_store = moteur.metadonnees
        etat.object_store = moteur.fichiers
        etat.suivi = SuiviMLflow(
            {
                "modele": modele.nom,
                "index": moteur.version_index,
                "encodeur_texte": type(moteur.encodeur_texte).__name__,
                "reranker": "regles-v1",
                **{
                    f"prompt_{nom}": str(prompt["version"])
                    for nom, prompt in modele.prompts.items()
                },
            }
        )
        try:
            modele.prechauffer()
        except Exception as exc:  # l'agent sait répondre par extrait sans le modèle
            LOGGER.warning("Modèle non préchargé : %s", type(exc).__name__)
        etat.agent = AgentMaintiDoc(
            moteur.recherche, modele, ClientMCP(), RapidOCREngine(), budgets=budgets
        )
        LOGGER.info("Assistant prêt.")
    except Exception:
        LOGGER.exception("Chargement de l'assistant impossible.")


@asynccontextmanager
async def _demarrage(application: FastAPI) -> AsyncIterator[None]:
    threading.Thread(target=_charger, args=(application,), daemon=True).start()
    yield


app = create_app(demarrage=_demarrage)
