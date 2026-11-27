import os
import uuid

import pytest
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def database_url() -> str:
    value = os.getenv("TEST_DATABASE_URL")
    if not value:
        pytest.skip("TEST_DATABASE_URL no esta configurada")
    return value


def test_existing_terrain_contract_and_postgis(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.connect() as connection:
        row = (
            connection.execute(
                text(
                    """
                SELECT terreno_id, activo,
                       ST_Covers(poligono, ST_SetSRID(ST_MakePoint(-71.531, -16.399), 4326)) inside,
                       ST_SRID(poligono) srid
                FROM terrenos WHERE terreno_id = 1
                """
                )
            )
            .mappings()
            .one()
        )
    assert row["activo"] is True
    assert row["inside"] is True
    assert row["srid"] == 4326


def test_sql_schema_references_existing_terrain(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        prototype_id = connection.execute(
            text(
                "INSERT INTO mildiu_prototipos(codigo, descripcion) VALUES (:c, 'test') RETURNING prototipo_id"
            ),
            {"c": f"TEST-{uuid.uuid4()}"},
        ).scalar_one()
        connection.execute(
            text("INSERT INTO mildiu_prototipos_terrenos(prototipo_id, terreno_id) VALUES (:p, 1)"),
            {"p": prototype_id},
        )
        count = connection.execute(
            text(
                "SELECT count(*) FROM mildiu_prototipos_terrenos WHERE prototipo_id=:p AND terreno_id=1"
            ),
            {"p": prototype_id},
        ).scalar_one()
    assert count == 1
