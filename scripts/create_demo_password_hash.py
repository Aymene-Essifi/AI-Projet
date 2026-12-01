from __future__ import annotations

import getpass

from app.auth import hash_password


def main() -> None:
    password = getpass.getpass("Mot de passe de démonstration : ")
    confirmation = getpass.getpass("Confirmez le mot de passe : ")
    if password != confirmation:
        raise SystemExit("Les mots de passe ne correspondent pas.")
    if len(password) < 12:
        raise SystemExit("Utilisez au moins 12 caractères.")
    print(hash_password(password))


if __name__ == "__main__":
    main()
