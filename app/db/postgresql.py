from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import Engine, inspect, text


class PostgreSQLConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class PostgreSQLDiagnostics:
    database: str
    server_version: str
    timezone: str
    postgis_version: str
    terrain_table: str
    terrain_id_type: str
    terrain_geometry_type: str
    terrain_srid: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def install_postgis(engine: Engine) -> None:
    _require_postgresql(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))


def validate_postgresql(engine: Engine) -> PostgreSQLDiagnostics:
    _require_postgresql(engine)
    with engine.connect() as connection:
        server = (
            connection.execute(
                text(
                    """
                SELECT
                    current_database() AS database,
                    current_setting('server_version') AS server_version,
                    current_setting('TimeZone') AS timezone,
                    EXISTS (
                        SELECT 1 FROM pg_available_extensions WHERE name = 'postgis'
                    ) AS postgis_available,
                    EXISTS (
                        SELECT 1 FROM pg_extension WHERE extname = 'postgis'
                    ) AS postgis_installed
                """
                )
            )
            .mappings()
            .one()
        )
        if not server["postgis_available"]:
            raise PostgreSQLConfigurationError(
                "PostGIS no esta disponible en esta instalacion de PostgreSQL."
            )
        if not server["postgis_installed"]:
            raise PostgreSQLConfigurationError(
                "PostGIS esta disponible pero no habilitado en la base; use --install-postgis."
            )
        if not inspect(connection).has_table("terrenos", schema="public"):
            raise PostgreSQLConfigurationError(
                "No existe public.terrenos; conecte la base preliminar de QuinuAlert."
            )
        columns = {
            row["column_name"]: row
            for row in connection.execute(
                text(
                    """
                    SELECT column_name, data_type, udt_name, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'terrenos'
                    """
                )
            ).mappings()
        }
        required = {"terreno_id", "propietario_id", "poligono", "activo"}
        missing = sorted(required - columns.keys())
        if missing:
            raise PostgreSQLConfigurationError(
                f"public.terrenos no contiene columnas requeridas: {', '.join(missing)}"
            )
        if columns["terreno_id"]["data_type"] != "bigint":
            raise PostgreSQLConfigurationError("terrenos.terreno_id debe ser BIGINT.")
        if columns["propietario_id"]["data_type"] != "bigint":
            raise PostgreSQLConfigurationError("terrenos.propietario_id debe ser BIGINT.")
        if columns["poligono"]["udt_name"] != "geometry":
            raise PostgreSQLConfigurationError("terrenos.poligono debe ser geometry.")
        geometry = (
            connection.execute(
                text(
                    """
                SELECT
                    postgis_typmod_type(a.atttypmod) AS geometry_type,
                    postgis_typmod_srid(a.atttypmod) AS srid
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relname = 'terrenos'
                  AND a.attname = 'poligono'
                  AND NOT a.attisdropped
                """
                )
            )
            .mappings()
            .one()
        )
        if geometry["geometry_type"].upper() != "POLYGON" or geometry["srid"] != 4326:
            raise PostgreSQLConfigurationError(
                "terrenos.poligono debe ser geometry(Polygon, 4326)."
            )
        postgis_version = connection.scalar(text("SELECT postgis_full_version()"))
        return PostgreSQLDiagnostics(
            database=server["database"],
            server_version=server["server_version"],
            timezone=server["timezone"],
            postgis_version=postgis_version,
            terrain_table="public.terrenos",
            terrain_id_type="BIGINT",
            terrain_geometry_type=geometry["geometry_type"],
            terrain_srid=geometry["srid"],
        )


def _require_postgresql(engine: Engine) -> None:
    if engine.dialect.name != "postgresql" or engine.dialect.driver != "psycopg":
        raise PostgreSQLConfigurationError(
            "QuinuAlert requiere PostgreSQL mediante el controlador psycopg."
        )
