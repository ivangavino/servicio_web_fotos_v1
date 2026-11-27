import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import APIError
from app.models.mildiu import (
    Classification,
    Detection,
    GeoValidationStatus,
    Trajectory,
)
from app.models.mildiu import (
    Session as MonitoringSession,
)


def _validate_point(coordinates: Any) -> tuple[float, float]:
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise APIError(422, "INVALID_GEOSPATIAL_DATA", "Una coordenada Point es invalida.")
    longitude, latitude = coordinates[0], coordinates[1]
    if isinstance(longitude, bool) or isinstance(latitude, bool):
        raise APIError(422, "INVALID_GEOSPATIAL_DATA", "Las coordenadas deben ser numericas.")
    try:
        longitude = float(longitude)
        latitude = float(latitude)
    except (TypeError, ValueError) as exc:
        raise APIError(
            422, "INVALID_GEOSPATIAL_DATA", "Las coordenadas deben ser numericas."
        ) from exc
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
        raise APIError(422, "INVALID_GEOSPATIAL_DATA", "Coordenada fuera de rango.")
    return longitude, latitude


class GeospatialValidator:
    def __init__(self, settings: Settings) -> None:
        self.tolerance = settings.mildiu_geospatial_tolerance_meters
        self.policy = settings.mildiu_geospatial_validation_policy

    def validate_point(
        self, db: Session, terrain_id: int, longitude: float, latitude: float
    ) -> tuple[GeoValidationStatus, float]:
        result = (
            db.execute(
                text(
                    """
                SELECT
                    ST_Covers(poligono, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)) AS covered,
                    ST_DWithin(
                        poligono::geography,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                        :tolerance
                    ) AS within_tolerance,
                    ST_Distance(
                        poligono::geography,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography
                    ) AS distance
                FROM terrenos WHERE terreno_id = :terrain_id
                """
                ),
                {
                    "lon": longitude,
                    "lat": latitude,
                    "tolerance": self.tolerance,
                    "terrain_id": terrain_id,
                },
            )
            .mappings()
            .one()
        )
        if result["covered"]:
            return GeoValidationStatus.INSIDE_PLOT, 0.0
        if result["within_tolerance"]:
            return GeoValidationStatus.WITHIN_TOLERANCE, float(result["distance"])
        return GeoValidationStatus.OUTSIDE_PLOT, float(result["distance"])

    def ingest_detection_file(
        self, db: Session, session: MonitoringSession, path: Path, georeferenced: bool
    ) -> int:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise APIError(
                422, "INVALID_GEOSPATIAL_DATA", "Archivo de detecciones invalido."
            ) from exc

        if georeferenced:
            if data.get("type") != "FeatureCollection" or not isinstance(
                data.get("features"), list
            ):
                raise APIError(
                    422, "INVALID_GEOSPATIAL_DATA", "Se esperaba GeoJSON FeatureCollection."
                )
            records = [
                (item.get("properties", {}), item.get("geometry")) for item in data["features"]
            ]
        else:
            raw_records = data.get("detecciones", data) if isinstance(data, dict) else data
            if not isinstance(raw_records, list):
                raise APIError(
                    422, "INVALID_GEOSPATIAL_DATA", "Se esperaba una lista de detecciones."
                )
            records = [(item, None) for item in raw_records]

        added = 0
        for properties, geometry in records:
            if not isinstance(properties, dict):
                raise APIError(
                    422, "INVALID_GEOSPATIAL_DATA", "Propiedades de deteccion invalidas."
                )
            try:
                image_uuid = uuid.UUID(str(properties["imagen_uuid"]))
                captured = datetime.fromisoformat(
                    str(properties["capturado_en"]).replace("Z", "+00:00")
                )
                if captured.tzinfo is None:
                    raise ValueError("timestamp sin zona")
                category = Classification(str(properties["clasificacion"]))
                confidence = properties.get("confianza")
                if confidence is not None and not 0 <= float(confidence) <= 1:
                    raise ValueError("confianza")
            except (KeyError, TypeError, ValueError) as exc:
                raise APIError(
                    422, "INVALID_GEOSPATIAL_DATA", "Metadatos de deteccion invalidos."
                ) from exc
            if db.scalar(
                select(func.count())
                .select_from(Detection)
                .where(
                    Detection.sesion_id == session.sesion_id, Detection.imagen_uuid == image_uuid
                )
            ):
                raise APIError(409, "FILE_CONTENT_CONFLICT", "Una imagen aparece mas de una vez.")

            longitude = latitude = distance = None
            location = None
            geo_status = GeoValidationStatus.NO_GEOLOCATION
            if geometry is not None:
                if not isinstance(geometry, dict) or geometry.get("type") != "Point":
                    raise APIError(
                        422, "INVALID_GEOSPATIAL_DATA", "Solo se admiten puntos para detecciones."
                    )
                longitude, latitude = _validate_point(geometry.get("coordinates"))
                geo_status, distance = self.validate_point(
                    db, session.terreno_id, longitude, latitude
                )
                location = WKTElement(f"POINT({longitude} {latitude})", srid=4326)
                if geo_status == GeoValidationStatus.OUTSIDE_PLOT and self.policy == "REJECT":
                    raise APIError(
                        422,
                        "GEOLOCATION_OUTSIDE_TERRENO",
                        "Una deteccion excede la tolerancia del terreno.",
                    )
            detection = Detection(
                sesion_id=session.sesion_id,
                imagen_uuid=image_uuid,
                capturado_en=captured,
                ubicacion=location,
                latitud_original=latitude,
                longitud_original=longitude,
                clasificacion=category,
                confianza=float(confidence) if confidence is not None else None,
                precision_gnss_metros=properties.get("precision_gnss_metros"),
                estado_gnss=properties.get("estado_gnss"),
                estado_validacion_geoespacial=geo_status,
                distancia_terreno_metros=distance,
                es_representativa=bool(properties.get("es_representativa", False)),
                metadatos=properties.get("metadatos", {}),
            )
            db.add(detection)
            added += 1
        db.flush()
        return added

    def ingest_trajectory(self, db: Session, session: MonitoringSession, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise APIError(422, "INVALID_GEOSPATIAL_DATA", "Trayectoria GeoJSON invalida.") from exc
        geometry = data
        if data.get("type") == "Feature":
            geometry = data.get("geometry")
        elif data.get("type") == "FeatureCollection":
            features = data.get("features", [])
            if len(features) != 1:
                raise APIError(
                    422, "INVALID_GEOSPATIAL_DATA", "La trayectoria debe contener una geometria."
                )
            geometry = features[0].get("geometry")
        if not isinstance(geometry, dict) or geometry.get("type") not in {
            "LineString",
            "MultiLineString",
        }:
            raise APIError(
                422, "INVALID_GEOSPATIAL_DATA", "Trayectoria debe ser LineString o MultiLineString."
            )
        coordinate_sets = geometry.get("coordinates", [])
        lines = [coordinate_sets] if geometry["type"] == "LineString" else coordinate_sets
        if not lines or any(not isinstance(line, list) or len(line) < 2 for line in lines):
            raise APIError(
                422, "INVALID_GEOSPATIAL_DATA", "Trayectoria sin suficientes coordenadas."
            )
        for line in lines:
            for coordinate in line:
                _validate_point(coordinate)
        geometry_json = json.dumps(geometry, separators=(",", ":"))
        metrics = (
            db.execute(
                text(
                    """
                WITH g AS (
                    SELECT ST_Multi(ST_Force2D(ST_SetSRID(ST_GeomFromGeoJSON(:geometry), 4326))) AS geom
                )
                SELECT
                    ST_AsText(g.geom) AS wkt,
                    ST_Length(g.geom::geography) AS total,
                    ST_Length(
                        ST_CollectionExtract(ST_Intersection(g.geom, t.poligono), 2)::geography
                    ) AS inside,
                    ST_Intersects(g.geom, t.poligono) AS intersects
                FROM g CROSS JOIN terrenos t WHERE t.terreno_id = :terrain_id
                """
                ),
                {"geometry": geometry_json, "terrain_id": session.terreno_id},
            )
            .mappings()
            .one()
        )
        total = float(metrics["total"] or 0)
        inside = float(metrics["inside"] or 0)
        db.add(
            Trajectory(
                sesion_id=session.sesion_id,
                geometria=WKTElement(metrics["wkt"], srid=4326),
                distancia_metros=total,
                distancia_dentro_terreno_metros=inside,
                distancia_fuera_terreno_metros=max(0.0, total - inside),
                estado_validacion="INTERSECTS_PLOT" if metrics["intersects"] else "OUTSIDE_PLOT",
                metadatos={"porcentaje_dentro": inside * 100 / total if total else None},
            )
        )
        db.flush()
