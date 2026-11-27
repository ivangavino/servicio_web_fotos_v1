"""Genera una sesion reproducible de 500 capturas para pruebas, sin ejecutar YOLO."""

import argparse
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

SESSION_NAMESPACE = uuid.UUID("a3dbd715-3b2b-4205-bfa9-10cf45487f35")


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def declaration(
    path: Path,
    root: Path,
    product: str,
    mime: str,
    required: bool = True,
    metadata: dict | None = None,
) -> dict:
    content = path.read_bytes()
    relative = path.relative_to(root).as_posix()
    return {
        "archivo_id": str(uuid.uuid5(SESSION_NAMESPACE, relative)),
        "nombre": path.name,
        "tipo_producto": product,
        "mime_type": mime,
        "tamano_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "obligatorio": required,
        "metadatos": {"ruta_relativa": relative, **(metadata or {})},
    }


def generate(root: Path, device_code: str, terrain_id: int) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    session_id = uuid.uuid5(SESSION_NAMESPACE, f"{device_code}:{terrain_id}:example")
    started = datetime(2026, 11, 27, 14, 0, tzinfo=UTC)
    georeferenced_features = []
    unlocated = []
    categories = ["HEALTHY"] * 300 + ["MILDEW"] * 140 + ["POSSIBLE_MILDEW"] * 40
    for index, category in enumerate(categories):
        record = {
            "imagen_uuid": str(uuid.uuid5(session_id, f"image-{index}")),
            "capturado_en": (started + timedelta(seconds=index * 5))
            .isoformat()
            .replace("+00:00", "Z"),
            "clasificacion": category,
            "confianza": 0.93 if category != "POSSIBLE_MILDEW" else 0.55,
            "precision_gnss_metros": 2.5,
            "estado_gnss": "FIX_3D",
            "es_representativa": index in {0, 1, 2, 300, 301, 302, 440, 441, 442},
            "metadatos": {"model": "simulated-yolo"},
        }
        if index < 470:
            # Ajuste estas coordenadas para el poligono del terreno de prueba.
            lon = -71.531 + (index % 20) * 0.00001
            lat = -16.399 + (index % 15) * 0.00001
            georeferenced_features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": record,
                }
            )
        else:
            unlocated.append(record)
    for index in range(480, 500):
        record = {
            "imagen_uuid": str(uuid.uuid5(session_id, f"image-{index}")),
            "capturado_en": (started + timedelta(seconds=index * 5))
            .isoformat()
            .replace("+00:00", "Z"),
            "clasificacion": "DISCARDED",
            "confianza": None,
            "precision_gnss_metros": 3.0,
            "estado_gnss": "FIX_3D",
            "es_representativa": False,
            "metadatos": {"discard_reason": "blur"},
        }
        georeferenced_features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-71.5309, -16.3989]},
                "properties": record,
            }
        )

    detections_path = root / "geoespacial" / "detecciones.geojson"
    unlocated_path = root / "geoespacial" / "detecciones_sin_geolocalizacion.json"
    trajectory_path = root / "geoespacial" / "trayectoria.geojson"
    heatmap_path = root / "mapas" / "mildiu.png"
    write_json(detections_path, {"type": "FeatureCollection", "features": georeferenced_features})
    write_json(unlocated_path, {"detecciones": unlocated})
    write_json(
        trajectory_path,
        {
            "type": "MultiLineString",
            "coordinates": [
                [[-71.531, -16.399], [-71.5309, -16.3989]],
                [[-71.5308, -16.3988], [-71.5307, -16.3987]],
            ],
        },
    )
    heatmap_path.parent.mkdir(parents=True, exist_ok=True)
    heatmap_path.write_bytes(b"\x89PNG\r\n\x1a\nSIMULATED-HEATMAP")

    files = [
        declaration(trajectory_path, root, "TRAYECTORIA", "application/geo+json"),
        declaration(detections_path, root, "DETECCIONES", "application/geo+json"),
        declaration(unlocated_path, root, "DETECCIONES_SIN_GEOLOCALIZACION", "application/json"),
        declaration(
            heatmap_path,
            root,
            "MAPA_CALOR",
            "image/png",
            False,
            {
                "extension_geografica": [-71.532, -16.4, -71.529, -16.397],
                "sistema_referencia": "EPSG:4326",
                "metodo_generacion": "simulado",
                "radio_influencia_metros": 5,
            },
        ),
    ]
    representative_indexes = [0, 1, 2, 300, 301, 302, 440, 441, 442]
    for index in representative_indexes:
        category = categories[index]
        image_path = root / "imagenes" / category.lower() / f"representativa_{index}.jpg"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(b"\xff\xd8\xffSIMULATED-JPEG-" + str(index).encode())
        files.append(
            declaration(
                image_path,
                root,
                "IMAGEN_REPRESENTATIVA",
                "image/jpeg",
                metadata={
                    "imagen_uuid": str(uuid.uuid5(session_id, f"image-{index}")),
                    "clasificacion": category,
                },
            )
        )
    manifest = {
        "schema_version": "1.0",
        "sesion_id": str(session_id),
        "prototipo_codigo": device_code,
        "terreno_id": terrain_id,
        "inicio_en": started.isoformat().replace("+00:00", "Z"),
        "fin_en": (started + timedelta(seconds=2700)).isoformat().replace("+00:00", "Z"),
        "duracion_segundos": 2700,
        "distancia_metros": 350.5,
        "modelo_version": "simulated-1.0.0",
        "software_version": "1.0.0",
        "observaciones": "Datos sinteticos para integracion; no representan diagnostico fitopatologico.",
        "estadisticas": {
            "total_capturadas": 500,
            "total_procesadas": 500,
            "total_no_procesadas": 0,
            "total_validas": 480,
            "sin_mildiu": 300,
            "con_mildiu": 140,
            "posible_mildiu": 40,
            "descartadas": 20,
            "georreferenciadas_validas": 470,
            "sin_georreferenciacion_valida": 10,
            "porcentaje_sin_mildiu": 62.5,
            "porcentaje_mildiu": 29.1666666667,
            "porcentaje_posible_mildiu": 8.3333333333,
        },
        "imagenes_representativas": {"sin_mildiu": 3, "con_mildiu": 3, "posible_mildiu": 3},
        "cantidad_archivos": len(files),
        "tamano_total_archivos": sum(item["tamano_bytes"] for item in files),
        "archivos": files,
    }
    write_json(root / "manifest.json", manifest)
    return root


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--device-code", default="PROT-001")
    parser.add_argument("--terrain-id", type=int, default=1)
    args = parser.parse_args()
    print(generate(args.output, args.device_code, args.terrain_id))


if __name__ == "__main__":
    main()
