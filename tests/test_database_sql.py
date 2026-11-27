from pathlib import Path


def test_postgresql_schema_is_safe_and_complete() -> None:
    sql = Path("database/quinualert_mildiu.sql").read_text(encoding="utf-8")
    normalized = " ".join(sql.upper().split())
    expected_tables = {
        "mildiu_prototipos",
        "mildiu_prototipos_credenciales",
        "mildiu_prototipos_terrenos",
        "mildiu_sesiones",
        "mildiu_sesiones_estadisticas",
        "mildiu_sesiones_archivos",
        "mildiu_trayectorias",
        "mildiu_detecciones",
        "mildiu_imagenes_representativas",
        "mildiu_productos_geoespaciales",
        "mildiu_eventos_recepcion",
    }
    for table in expected_tables:
        assert f"CREATE TABLE IF NOT EXISTS PUBLIC.{table.upper()}" in normalized
    assert "CREATE EXTENSION IF NOT EXISTS POSTGIS" in normalized
    assert "REFERENCES PUBLIC.TERRENOS(TERRENO_ID)" in normalized
    assert "CREATE DATABASE" not in normalized
    assert "DROP TABLE" not in normalized
    assert "TRUNCATE" not in normalized
