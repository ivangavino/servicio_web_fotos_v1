import hashlib
import json
import os
import re
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from defusedxml import ElementTree as SafeElementTree
from fastapi import UploadFile

from app.core.config import Settings
from app.core.errors import APIError

MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "application/json": ".json",
    "application/geo+json": ".geojson",
    "application/vnd.google-earth.kml+xml": ".kml",
    "application/vnd.google-earth.kmz": ".kmz",
}
SAFE_SEGMENT = re.compile(r"[^a-zA-Z0-9_-]+")


@dataclass(frozen=True)
class StoredUpload:
    relative_path: str
    stored_name: str
    sha256: str
    size: int


class LocalStorage:
    def __init__(self, settings: Settings) -> None:
        self.root = settings.mildiu_storage_path.resolve()
        self.temp_root = settings.mildiu_temp_storage_path.resolve()
        self.max_file_size = settings.mildiu_max_file_size_bytes
        self.allowed_types = set(settings.mildiu_allowed_file_types)
        self.root.mkdir(parents=True, exist_ok=True)
        self.temp_root.mkdir(parents=True, exist_ok=True)

    def resolve_private_path(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise APIError(400, "INVALID_STORAGE_PATH", "Ruta de almacenamiento invalida.")
        return candidate

    async def store_validated(
        self,
        *,
        upload: UploadFile,
        terrain_id: int,
        device_code: str,
        session_id: uuid.UUID,
        started_at: datetime,
        product_type: str,
        expected_mime: str,
        expected_size: int,
        expected_sha256: str,
    ) -> StoredUpload:
        actual_mime = (upload.content_type or "").lower().split(";", 1)[0].strip()
        expected_mime = expected_mime.lower()
        if expected_mime not in self.allowed_types or actual_mime != expected_mime:
            raise APIError(415, "UNSUPPORTED_FILE_TYPE", "Tipo MIME no permitido o inconsistente.")
        extension = MIME_EXTENSIONS.get(expected_mime)
        if extension is None:
            raise APIError(415, "UNSUPPORTED_FILE_TYPE", "Tipo MIME no permitido.")

        temp_path = self.temp_root / f"{uuid.uuid4().hex}.part"
        digest = hashlib.sha256()
        size = 0
        try:
            with temp_path.open("xb") as output:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > self.max_file_size:
                        raise APIError(
                            413, "FILE_TOO_LARGE", "El archivo excede el tamano permitido."
                        )
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            actual_hash = digest.hexdigest()
            if size != expected_size:
                raise APIError(
                    422, "FILE_SIZE_MISMATCH", "El tamano no coincide con el manifiesto."
                )
            if actual_hash != expected_sha256.lower():
                raise APIError(422, "FILE_HASH_MISMATCH", "El hash no coincide con el manifiesto.")
            self._validate_content(temp_path, expected_mime)

            product_segment = SAFE_SEGMENT.sub("_", product_type.lower()).strip("_") or "otros"
            device_segment = SAFE_SEGMENT.sub("_", device_code).strip("_") or "dispositivo"
            stored_name = f"{uuid.uuid4().hex}{extension}"
            destination = (
                self.root
                / f"terreno_{terrain_id}"
                / f"prototipo_{device_segment}"
                / started_at.strftime("%Y/%m/%d")
                / f"sesion_{session_id}"
                / product_segment
                / stored_name
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp_path, destination)
            relative = destination.relative_to(self.root).as_posix()
            return StoredUpload(relative, stored_name, actual_hash, size)
        finally:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)

    async def validate_retransmission(
        self,
        upload: UploadFile,
        *,
        expected_mime: str,
        expected_size: int,
        expected_sha256: str,
    ) -> None:
        actual_mime = (upload.content_type or "").lower().split(";", 1)[0].strip()
        if actual_mime != expected_mime.lower():
            raise APIError(
                409, "FILE_CONTENT_CONFLICT", "El tipo del archivo retransmitido cambio."
            )
        digest = hashlib.sha256()
        size = 0
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > self.max_file_size:
                raise APIError(413, "FILE_TOO_LARGE", "El archivo excede el tamano permitido.")
            digest.update(chunk)
        if size != expected_size or digest.hexdigest() != expected_sha256.lower():
            raise APIError(
                409, "FILE_CONTENT_CONFLICT", "El archivo retransmitido tiene otro contenido."
            )

    def _validate_content(self, path: Path, mime_type: str) -> None:
        with path.open("rb") as source:
            prefix = source.read(16)
        if mime_type == "image/jpeg" and not prefix.startswith(b"\xff\xd8\xff"):
            raise APIError(415, "UNSUPPORTED_FILE_TYPE", "El contenido no es JPEG.")
        if mime_type == "image/png" and not prefix.startswith(b"\x89PNG\r\n\x1a\n"):
            raise APIError(415, "UNSUPPORTED_FILE_TYPE", "El contenido no es PNG.")
        if mime_type in {"application/json", "application/geo+json"}:
            try:
                with path.open("r", encoding="utf-8") as source:
                    value = json.load(source)
                if not isinstance(value, (dict, list)):
                    raise ValueError("La raiz debe ser objeto o arreglo")
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                raise APIError(422, "INVALID_FILE_CONTENT", "JSON invalido.") from exc
        if mime_type == "application/vnd.google-earth.kml+xml":
            self._validate_kml(path.read_bytes())
        if mime_type == "application/vnd.google-earth.kmz":
            self._validate_kmz(path)

    def _validate_kml(self, content: bytes) -> None:
        lowered = content.lower()
        if b"<!doctype" in lowered or b"<!entity" in lowered:
            raise APIError(422, "INVALID_FILE_CONTENT", "KML con declaraciones XML no permitidas.")
        try:
            root = SafeElementTree.fromstring(content)
        except Exception as exc:
            raise APIError(422, "INVALID_FILE_CONTENT", "KML invalido.") from exc
        for element in root.iter():
            if element.tag.lower().endswith("href") and element.text:
                target = element.text.strip().lower()
                if target.startswith(("http://", "https://", "file://")):
                    raise APIError(422, "INVALID_FILE_CONTENT", "KML con referencia externa.")

    def _validate_kmz(self, path: Path) -> None:
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if not entries or len(entries) > 100:
                    raise APIError(
                        422, "INVALID_FILE_CONTENT", "KMZ vacio o con demasiadas entradas."
                    )
                total_uncompressed = 0
                kml_found = False
                for entry in entries:
                    member = Path(entry.filename)
                    if member.is_absolute() or ".." in member.parts:
                        raise APIError(
                            422, "INVALID_FILE_CONTENT", "KMZ contiene una ruta insegura."
                        )
                    total_uncompressed += entry.file_size
                    if total_uncompressed > self.max_file_size * 4:
                        raise APIError(413, "FILE_TOO_LARGE", "KMZ excede el limite descomprimido.")
                    if entry.compress_size and entry.file_size / entry.compress_size > 100:
                        raise APIError(
                            422, "INVALID_FILE_CONTENT", "KMZ con expansion desproporcionada."
                        )
                    if member.suffix.lower() == ".kml":
                        kml_found = True
                        self._validate_kml(archive.read(entry))
                if not kml_found:
                    raise APIError(422, "INVALID_FILE_CONTENT", "KMZ no contiene KML.")
        except zipfile.BadZipFile as exc:
            raise APIError(422, "INVALID_FILE_CONTENT", "KMZ invalido.") from exc
