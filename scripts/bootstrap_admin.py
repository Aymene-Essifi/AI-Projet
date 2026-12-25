from __future__ import annotations

import getpass
import json
import re
import secrets
import subprocess
from pathlib import Path

from dotenv import dotenv_values, set_key

from app.auth import hash_password


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
ADMIN_GROUPS = ["GRP-CMP", "GRP-PMP", "GRP-SUP"]
_USER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{2,127}$")


def _check_env_is_ignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", ".env"],
        cwd=ROOT,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit("Refusing to store credentials: .env is not ignored by Git.")


def _configured_users(value: str | None) -> list[dict[str, object]]:
    if not value:
        return []
    try:
        users = json.loads(value)
    except json.JSONDecodeError as exc:
        raise SystemExit("DEMO_USERS_JSON must contain a valid JSON array.") from exc
    if not isinstance(users, list):
        raise SystemExit("DEMO_USERS_JSON must contain a valid JSON array.")
    for user in users:
        if not isinstance(user, dict) or set(user) != {
            "user_id",
            "password_hash",
            "groups",
        }:
            raise SystemExit("A configured demo user has an invalid shape.")
        if (
            not isinstance(user["user_id"], str)
            or not isinstance(user["password_hash"], str)
            or not isinstance(user["groups"], list)
            or not user["groups"]
            or not all(isinstance(group, str) and group for group in user["groups"])
        ):
            raise SystemExit("A configured demo user has invalid values.")
    return users


def main() -> None:
    _check_env_is_ignored()
    values = dotenv_values(ENV_PATH)
    users = _configured_users(values.get("DEMO_USERS_JSON"))
    if any("GRP-SUP" in user["groups"] for user in users):
        raise SystemExit("An administrator is already configured.")

    user_id = input("Identifiant administrateur [admin] : ").strip() or "admin"
    if not _USER_ID.fullmatch(user_id):
        raise SystemExit(
            "Use 3-128 letters, digits, dots, underscores, @, +, or hyphens."
        )
    if any(
        user["user_id"].casefold() == user_id.casefold()
        for user in users
        if isinstance(user["user_id"], str)
    ):
        raise SystemExit("This user ID is already configured.")

    password = getpass.getpass("Mot de passe administrateur (12 caractères min.) : ")
    confirmation = getpass.getpass("Confirmez le mot de passe : ")
    if password != confirmation:
        raise SystemExit("The passwords do not match.")
    if not 12 <= len(password) <= 256:
        raise SystemExit("The password must contain between 12 and 256 characters.")

    secret = (values.get("APP_AUTH_SECRET") or "").strip()
    if len(secret.encode("utf-8")) < 32 or "CHANGE-ME" in secret:
        secret = secrets.token_urlsafe(48)
    users.append(
        {
            "user_id": user_id,
            "password_hash": hash_password(password),
            "groups": ADMIN_GROUPS,
        }
    )
    secret_updated = set_key(ENV_PATH, "APP_AUTH_SECRET", secret)
    users_updated = set_key(
        ENV_PATH,
        "DEMO_USERS_JSON",
        json.dumps(users, ensure_ascii=False, separators=(",", ":")),
    )
    if not secret_updated[0] or not users_updated[0]:
        raise SystemExit("Unable to update the local .env file.")
    print(f"Compte administrateur créé : {user_id}")
    print("Groupes attribués : GRP-CMP, GRP-PMP, GRP-SUP")
    print("Redémarrez l’API pour activer le compte.")


if __name__ == "__main__":
    main()
