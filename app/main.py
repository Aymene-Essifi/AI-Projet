from __future__ import annotations

import base64
import binascii
import io
from pathlib import Path
from typing import Any

import requests
from authlib.integrations.base_client.errors import OAuthError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.answering import AnswerProvider, answer_with_evidence
from app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AuthenticationConfigurationError,
    DemoAuthenticator,
    hash_password,
)
from app.auth_store import ASSIGNABLE_GROUPS, AuthAccountStore
from app.channels import (
    ChannelAuthorizationError,
    ChannelConfigurationError,
    ChannelGateway,
    TelegramApiSender,
)
from app.entra import EntraConfigurationError, EntraOIDCAuthenticator
from app.external_identity import (
    ExternalIdentityConfigurationError,
    ExternalUserDirectory,
)
from app.mcp_api import MCPBackendConfigurationError, MCPWorkflowService
from app.mcp_workflow import MCPToolError
from app.retrieval import RetrievalIndex
from app.request_guard import RequestGuardMiddleware
from app.security import AuthenticatedPrincipal, authorized_group_ids
from app.security_headers import SecurityHeadersMiddleware
from app.settings import Settings, settings
from app.vlm import VLMProviderError, build_vlm_provider


_SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


class SearchRequest(BaseModel):
    question: str = Field(default="", max_length=4_000)
    image_base64: str | None = Field(
        default=None,
        max_length=((settings.search_max_image_bytes + 2) // 3) * 4,
    )
    image_media_type: str | None = None
    limit: int = Field(default=5, ge=1, le=20)


class LoginRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegistrationRequest(StrictRequest):
    user_id: str = Field(
        min_length=3,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._@+-]{2,127}$",
    )
    password: str = Field(min_length=12, max_length=256)
    requested_groups: list[str] = Field(min_length=1, max_length=2)


class RegistrationApprovalRequest(StrictRequest):
    groups: list[str] = Field(min_length=1, max_length=2)


class EquipmentHistoryRequest(StrictRequest):
    equipment_id: str = Field(min_length=1, max_length=64)


class TicketDraftRequest(StrictRequest):
    equipment_id: str = Field(min_length=1, max_length=64)
    intervention_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4_000)


class TicketApprovalRequest(StrictRequest):
    approved: bool
    approved_content: TicketDraftRequest


def require_authenticated_principal(
    request: Request,
) -> AuthenticatedPrincipal:
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, AuthenticatedPrincipal):
        try:
            authorized_group_ids(principal)
        except PermissionError as exc:
            raise HTTPException(
                status_code=403,
                detail="The authenticated principal has no valid access group.",
            ) from exc
        return principal

    authenticator = getattr(request.app.state, "authenticator", None)
    if not isinstance(authenticator, DemoAuthenticator):
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured.",
        )
    try:
        principal = authenticator.verify_token(
            request.cookies.get(SESSION_COOKIE_NAME, "")
        )
    except AuthenticationConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured correctly.",
        ) from exc
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail="An authenticated principal is required.",
        )
    return principal


def require_administrator(
    principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
) -> AuthenticatedPrincipal:
    if "GRP-SUP" not in authorized_group_ids(principal):
        raise HTTPException(
            status_code=403,
            detail="Administrator access is required.",
        )
    return principal


def _decode_image(
    payload: SearchRequest,
    *,
    maximum_image_bytes: int = settings.search_max_image_bytes,
) -> bytes | None:
    if (payload.image_base64 is None) != (payload.image_media_type is None):
        raise HTTPException(
            status_code=422,
            detail="image_base64 and image_media_type must be supplied together.",
        )
    if payload.image_base64 is None:
        return None
    if payload.image_media_type not in _SUPPORTED_IMAGE_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Supported image types are JPEG, PNG, and WebP.",
        )
    try:
        image_bytes = base64.b64decode(payload.image_base64, validate=True)
    except binascii.Error as exc:
        raise HTTPException(
            status_code=422,
            detail="image_base64 must contain valid base64 data.",
        ) from exc
    if len(image_bytes) > maximum_image_bytes:
        raise HTTPException(status_code=413, detail="The image exceeds the size limit.")
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.verify()
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(
            status_code=422,
            detail="The uploaded file is not a readable image.",
        ) from exc
    return image_bytes


def create_app(
    retrieval_index: RetrievalIndex | None = None,
    *,
    answer_provider: AnswerProvider | None = None,
    configuration: Settings = settings,
    authenticator: DemoAuthenticator | None = None,
    mcp_workflow: MCPWorkflowService | None = None,
    entra_authenticator: EntraOIDCAuthenticator | None = None,
) -> FastAPI:
    index = retrieval_index or RetrievalIndex(
        configuration.retrieval_index_path,
        visual_min_similarity=configuration.search_visual_min_similarity,
    )
    application = FastAPI(title=configuration.app_name)
    account_store = AuthAccountStore(configuration.auth_database_path)
    application.state.auth_store = account_store
    allowed_hosts = [
        host.strip()
        for host in configuration.app_allowed_hosts.split(",")
        if host.strip()
    ]
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=allowed_hosts or ["*"],
    )
    application.add_middleware(
        SecurityHeadersMiddleware,
        production=configuration.app_env.lower() == "production",
    )
    application.add_middleware(
        RequestGuardMiddleware,
        max_request_bytes=configuration.max_request_bytes,
        rate_limit_requests=configuration.rate_limit_requests,
        rate_limit_window_seconds=configuration.rate_limit_window_seconds,
    )
    if len(configuration.app_auth_secret.encode("utf-8")) >= 32:
        application.add_middleware(
            SessionMiddleware,
            secret_key=configuration.app_auth_secret,
            same_site="lax",
            https_only=configuration.app_env.lower() == "production",
        )

    try:
        external_user_directory = ExternalUserDirectory(
            configuration.entra_user_groups_json
        )
    except ExternalIdentityConfigurationError as exc:
        external_user_directory = None
        external_identity_error: ExternalIdentityConfigurationError | None = exc
    else:
        external_identity_error = None
    if authenticator is None:
        application.state.authenticator = DemoAuthenticator(
            configuration.app_auth_secret,
            configuration.demo_users_json,
            external_user_directory=external_user_directory,
            account_store=account_store,
        )
    else:
        authenticator.set_account_store(account_store)
        application.state.authenticator = authenticator
    application.state.entra_authenticator = entra_authenticator
    application.state.entra_configuration_error = external_identity_error
    if entra_authenticator is None and external_identity_error is None:
        try:
            application.state.entra_authenticator = EntraOIDCAuthenticator(
                tenant_id=configuration.entra_tenant_id,
                client_id=configuration.entra_client_id,
                client_secret=configuration.entra_client_secret,
                redirect_uri=configuration.entra_redirect_uri,
                scope=configuration.entra_scope,
                user_directory=external_user_directory,
            )
        except EntraConfigurationError as exc:
            application.state.entra_configuration_error = exc
    application.state.mcp_workflow = mcp_workflow or MCPWorkflowService(
        configuration.postgres_url
    )
    resolved_answer_provider: AnswerProvider | None = answer_provider
    provider_resolution_attempted = answer_provider is not None

    def get_answer_provider() -> AnswerProvider | None:
        nonlocal resolved_answer_provider, provider_resolution_attempted
        if provider_resolution_attempted:
            return resolved_answer_provider

        provider_fields = (
            configuration.vlm_api_base_url,
            configuration.vlm_model,
            configuration.vlm_api_key,
        )
        limits = (
            configuration.vlm_max_image_bytes,
            configuration.vlm_max_context_chars,
            configuration.vlm_max_output_tokens,
        )
        if not any(value.strip() for value in provider_fields) and not any(
            value is not None for value in limits
        ):
            provider_resolution_attempted = True
            return None
        if not all(value.strip() for value in provider_fields) or not all(
            value is not None for value in limits
        ):
            raise HTTPException(
                status_code=503,
                detail="The optional VLM configuration is incomplete.",
            )
        try:
            resolved_answer_provider = build_vlm_provider(configuration)
        except ValueError as exc:
            raise HTTPException(
                status_code=503,
                detail="The optional VLM configuration is invalid.",
            ) from exc
        provider_resolution_attempted = True
        return resolved_answer_provider

    def answer_for_principal(
        question: str,
        principal: AuthenticatedPrincipal,
        *,
        image_bytes: bytes | None = None,
        image_media_type: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        results = index.search(
            question,
            principal,
            image_bytes=image_bytes,
            limit=limit,
        )
        try:
            provider = get_answer_provider() if results else None
            answer = answer_with_evidence(
                question,
                results,
                provider,
                image_bytes=image_bytes,
                image_media_type=image_media_type,
            )
        except VLMProviderError as exc:
            raise HTTPException(
                status_code=502,
                detail="The configured answer provider failed validation or request.",
            ) from exc
        return {**answer, "results": results}

    application.state.channel_gateway = ChannelGateway(
        channel_users_json=configuration.channel_users_json,
        telegram_webhook_secret=configuration.telegram_webhook_secret,
        discord_public_key=configuration.discord_public_key,
        principal_resolver=(
            application.state.authenticator.principal_for_user_id
        ),
        answer_callback=answer_for_principal,
        telegram_sender=TelegramApiSender(configuration.telegram_bot_token),
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "app": configuration.app_name,
            "env": configuration.app_env,
        }

    @application.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(
            Path(__file__).resolve().parents[1] / "web" / "index.html"
        )

    @application.post("/auth/login")
    def login(payload: LoginRequest) -> Response:
        try:
            authentication = application.state.authenticator.authenticate(
                payload.user_id,
                payload.password,
            )
        except AuthenticationConfigurationError as exc:
            raise HTTPException(
                status_code=503,
                detail="Demo authentication is not configured correctly.",
            ) from exc
        if authentication is None:
            raise HTTPException(
                status_code=401,
                detail="The user ID or password is incorrect.",
            )
        token, principal = authentication
        response = JSONResponse(
            {
                "authenticated": True,
                "user_id": principal.user_id,
            }
        )
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            secure=configuration.app_env.lower() == "production",
            samesite="strict",
            path="/",
        )
        return response

    @application.post("/auth/register", status_code=202)
    def register(payload: RegistrationRequest) -> dict[str, Any]:
        authenticator = application.state.authenticator
        try:
            authenticator.ensure_registration_admin()
        except AuthenticationConfigurationError as exc:
            raise HTTPException(
                status_code=503,
                detail="Registration is not configured correctly.",
            ) from exc
        if (
            len(set(payload.requested_groups)) != len(payload.requested_groups)
            or not set(payload.requested_groups).issubset(ASSIGNABLE_GROUPS)
        ):
            raise HTTPException(
                status_code=422,
                detail="Choose one or more valid equipment groups.",
            )
        password_hash = hash_password(payload.password)
        if not authenticator.has_user(payload.user_id):
            application.state.auth_store.submit_registration(
                payload.user_id,
                password_hash,
                payload.requested_groups,
            )
        return {
            "accepted": True,
            "message": (
                "Si l’identifiant est disponible, la demande sera examinée "
                "par un administrateur."
            ),
        }

    @application.get("/auth/admin/registrations")
    def list_registrations(
        _: AuthenticatedPrincipal = Depends(require_administrator),
    ) -> dict[str, list[dict[str, Any]]]:
        requests = application.state.auth_store.list_pending_registrations()
        return {
            "registrations": [
                {
                    "request_id": item.request_id,
                    "user_id": item.user_id,
                    "requested_groups": list(item.requested_groups),
                    "created_at": item.created_at,
                }
                for item in requests
            ]
        }

    @application.post("/auth/admin/registrations/{request_id}/approve")
    def approve_registration(
        request_id: str,
        payload: RegistrationApprovalRequest,
        _: AuthenticatedPrincipal = Depends(require_administrator),
    ) -> dict[str, Any]:
        if (
            len(set(payload.groups)) != len(payload.groups)
            or not set(payload.groups).issubset(ASSIGNABLE_GROUPS)
        ):
            raise HTTPException(
                status_code=422,
                detail="Choose one or more valid equipment groups.",
            )
        pending = application.state.auth_store.get_pending_registration(request_id)
        if pending is None:
            raise HTTPException(status_code=404, detail="Registration not found.")
        if application.state.authenticator.has_user(pending.user_id):
            raise HTTPException(
                status_code=409,
                detail="This user ID is already configured.",
            )
        account = application.state.auth_store.approve_registration(
            request_id,
            payload.groups,
        )
        if account is None:
            raise HTTPException(status_code=404, detail="Registration not found.")
        return {
            "approved": True,
            "user_id": account.user_id,
            "groups": sorted(account.groups),
        }

    @application.delete("/auth/admin/registrations/{request_id}")
    def reject_registration(
        request_id: str,
        _: AuthenticatedPrincipal = Depends(require_administrator),
    ) -> dict[str, bool]:
        if not application.state.auth_store.reject_registration(request_id):
            raise HTTPException(status_code=404, detail="Registration not found.")
        return {"rejected": True}

    @application.get("/auth/me")
    def current_user(
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        return {
            "user_id": principal.user_id,
            "groups": sorted(authorized_group_ids(principal)),
        }

    @application.post("/auth/logout")
    def logout() -> Response:
        response = JSONResponse({"authenticated": False})
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            secure=configuration.app_env.lower() == "production",
            httponly=True,
            samesite="strict",
            path="/",
        )
        return response

    @application.get("/auth/entra/login", include_in_schema=False)
    async def entra_login(request: Request) -> RedirectResponse:
        entra = request.app.state.entra_authenticator
        if entra is None:
            raise HTTPException(
                status_code=503,
                detail="Microsoft Entra authentication is not configured.",
            )
        try:
            return await entra.authorize_redirect(request)
        except OAuthError as exc:
            raise HTTPException(
                status_code=502,
                detail="Microsoft Entra authorization failed.",
            ) from exc

    @application.get("/auth/entra/status", include_in_schema=False)
    def entra_status(request: Request) -> dict[str, bool]:
        return {
            "configured": request.app.state.entra_authenticator is not None
        }

    @application.get("/auth/entra/callback", include_in_schema=False)
    async def entra_callback(request: Request) -> RedirectResponse:
        entra = request.app.state.entra_authenticator
        if entra is None:
            raise HTTPException(
                status_code=503,
                detail="Microsoft Entra authentication is not configured.",
            )
        try:
            principal = await entra.authorize_callback(request)
            token = request.app.state.authenticator.issue_external_token(principal)
        except (OAuthError, EntraConfigurationError) as exc:
            raise HTTPException(
                status_code=502,
                detail="Microsoft Entra callback validation failed.",
            ) from exc
        except (LookupError, PermissionError) as exc:
            raise HTTPException(
                status_code=403,
                detail="The Entra identity is not authorized.",
            ) from exc
        response = RedirectResponse("/", status_code=302)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            secure=configuration.app_env.lower() == "production",
            samesite="strict",
            path="/",
        )
        return response

    @application.post("/search")
    def search(
        payload: SearchRequest,
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        image_bytes = _decode_image(
            payload,
            maximum_image_bytes=configuration.search_max_image_bytes,
        )
        if not payload.question.strip() and image_bytes is None:
            raise HTTPException(
                status_code=422,
                detail="Provide a text question, an image, or both.",
            )
        results = index.search(
            payload.question,
            principal,
            image_bytes=image_bytes,
            limit=payload.limit,
        )
        return {
            "results": results,
            "status": "evidence_found" if results else "insufficient_evidence",
        }

    @application.get("/mcp/equipment/{equipment_id}")
    async def equipment_context(
        equipment_id: str,
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        if not equipment_id.strip() or len(equipment_id) > 64:
            raise HTTPException(
                status_code=422,
                detail="equipment_id must contain 1 to 64 characters.",
            )
        try:
            return await application.state.mcp_workflow.get_equipment_context(
                principal,
                equipment_id,
            )
        except MCPBackendConfigurationError as exc:
            raise HTTPException(status_code=503, detail="MCP is not configured.") from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Equipment was not found.") from exc
        except PermissionError as exc:
            raise HTTPException(
                status_code=403,
                detail="The user is not authorized for this equipment.",
            ) from exc
        except (MCPToolError, TimeoutError, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail="The maintenance history service failed.",
            ) from exc

    @application.post("/mcp/ticket-drafts")
    async def start_ticket_draft(
        payload: TicketDraftRequest,
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        try:
            return await application.state.mcp_workflow.start_ticket_draft(
                principal,
                payload.model_dump(),
            )
        except MCPBackendConfigurationError as exc:
            raise HTTPException(status_code=503, detail="MCP is not configured.") from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Equipment or intervention was not found.") from exc
        except PermissionError as exc:
            raise HTTPException(
                status_code=403,
                detail="The user is not authorized to create this ticket.",
            ) from exc
        except (MCPToolError, TimeoutError, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail="The maintenance ticket service failed.",
            ) from exc

    @application.get("/mcp/ticket-drafts/{thread_id}")
    async def get_ticket_draft(
        thread_id: str,
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        try:
            return await application.state.mcp_workflow.get_pending_ticket(
                principal,
                thread_id,
            )
        except MCPBackendConfigurationError as exc:
            raise HTTPException(status_code=503, detail="MCP is not configured.") from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Ticket approval was not found.") from exc
        except PermissionError as exc:
            raise HTTPException(
                status_code=403,
                detail="The user is not authorized to view this ticket draft.",
            ) from exc
        except (MCPToolError, TimeoutError, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail="The maintenance ticket service failed.",
            ) from exc

    @application.post("/mcp/ticket-drafts/{thread_id}/approval")
    async def approve_ticket_draft(
        thread_id: str,
        payload: TicketApprovalRequest,
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        try:
            return await application.state.mcp_workflow.approve_ticket_draft(
                principal,
                thread_id,
                payload.approved_content.model_dump(),
                payload.approved,
            )
        except MCPBackendConfigurationError as exc:
            raise HTTPException(status_code=503, detail="MCP is not configured.") from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Ticket approval was not found.") from exc
        except PermissionError as exc:
            raise HTTPException(
                status_code=403,
                detail="The user is not authorized to approve this ticket.",
            ) from exc
        except (MCPToolError, TimeoutError, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail="The maintenance ticket service failed.",
            ) from exc

    @application.post("/ask")
    def ask(
        payload: SearchRequest,
        principal: AuthenticatedPrincipal = Depends(require_authenticated_principal),
    ) -> dict[str, Any]:
        image_bytes = _decode_image(
            payload,
            maximum_image_bytes=configuration.search_max_image_bytes,
        )
        if not payload.question.strip() and image_bytes is None:
            raise HTTPException(
                status_code=422,
                detail="Provide a text question, an image, or both.",
            )
        return answer_for_principal(
            payload.question,
            principal,
            image_bytes=image_bytes,
            image_media_type=payload.image_media_type,
            limit=payload.limit,
        )

    @application.post("/channels/telegram/webhook", include_in_schema=False)
    async def telegram_webhook(request: Request) -> dict[str, bool]:
        try:
            payload = await request.json()
            application.state.channel_gateway.handle_telegram_update(
                payload,
                request.headers.get("X-Telegram-Bot-Api-Secret-Token"),
            )
        except ChannelConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ChannelAuthorizationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except (requests.RequestException, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail="The Telegram reply service failed.",
            ) from exc
        return {"ok": True}

    @application.post("/channels/discord/interactions", include_in_schema=False)
    async def discord_interactions(request: Request) -> dict[str, Any]:
        try:
            response = application.state.channel_gateway.handle_discord_interaction(
                await request.body(),
                request.headers.get("X-Signature-Ed25519"),
                request.headers.get("X-Signature-Timestamp"),
            )
        except ChannelConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ChannelAuthorizationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        return response

    return application


app = create_app()
