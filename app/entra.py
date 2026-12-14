from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from authlib.integrations.starlette_client import OAuth
from starlette.requests import Request
from starlette.responses import RedirectResponse

from app.external_identity import ExternalUserDirectory
from app.security import AuthenticatedPrincipal


class EntraConfigurationError(ValueError):
    pass


class EntraOIDCAuthenticator:
    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scope: str,
        user_directory: ExternalUserDirectory,
        oauth: OAuth | None = None,
    ) -> None:
        values = (tenant_id, client_id, client_secret, redirect_uri, scope)
        if not all(value.strip() for value in values):
            raise EntraConfigurationError(
                "Entra tenant, client, secret, redirect URI, and scope are required."
            )
        self._redirect_uri = redirect_uri
        self._user_directory = user_directory
        self._oauth = oauth or OAuth()
        self._oauth.register(
            "entra",
            client_id=client_id,
            client_secret=client_secret,
            server_metadata_url=(
                "https://login.microsoftonline.com/"
                f"{tenant_id}/v2.0/.well-known/openid-configuration"
            ),
            client_kwargs={"scope": scope},
        )

    async def authorize_redirect(self, request: Request) -> RedirectResponse:
        client = self._oauth.create_client("entra")
        return await client.authorize_redirect(
            request,
            redirect_uri=self._redirect_uri,
        )

    async def authorize_callback(self, request: Request) -> AuthenticatedPrincipal:
        client = self._oauth.create_client("entra")
        token = await client.authorize_access_token(request)
        user_info = token.get("userinfo")
        if not isinstance(user_info, Mapping):
            raise EntraConfigurationError(
                "Entra callback did not return a validated userinfo claim."
            )
        external_id = self._external_id(user_info)
        return self._user_directory.principal_for_external_id(external_id)

    @staticmethod
    def _external_id(claims: Mapping[str, Any]) -> str:
        for claim_name in ("oid", "preferred_username", "email", "sub"):
            value = claims.get(claim_name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        raise EntraConfigurationError(
            "Entra userinfo did not contain a usable identity claim."
        )
