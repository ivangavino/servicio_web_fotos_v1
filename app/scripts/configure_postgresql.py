"""Valida y, con confirmacion explicita, prepara PostgreSQL/PostGIS."""

import argparse
import json
import sys

from sqlalchemy.exc import SQLAlchemyError

from app.db.postgresql import (
    PostgreSQLConfigurationError,
    install_postgis,
    validate_postgresql,
)
from app.db.session import engine


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Comprueba la base PostgreSQL existente de QuinuAlert."
    )
    parser.add_argument(
        "--install-postgis",
        action="store_true",
        help="Ejecuta CREATE EXTENSION IF NOT EXISTS postgis.",
    )
    parser.add_argument(
        "--confirm-write",
        action="store_true",
        help="Confirmacion obligatoria para --install-postgis.",
    )
    args = parser.parse_args()
    if args.install_postgis and not args.confirm_write:
        parser.error("--confirm-write es obligatorio para operaciones que modifican la base")

    try:
        if args.install_postgis:
            install_postgis(engine)
        diagnostics = validate_postgresql(engine)
        print(json.dumps({"status": "ready", **diagnostics.as_dict()}, indent=2))
    except (PostgreSQLConfigurationError, SQLAlchemyError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}), file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
