import email.utils
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from raspberry_client.config import ClientConfig
from raspberry_client.queue import TransmissionQueue
from raspberry_client.signing import HMACSigner

RETRYABLE_STATUS = {429, 502, 503, 504}


class PermanentTransmissionError(RuntimeError):
    pass


class RetryableTransmissionError(RuntimeError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        self.retry_after = retry_after
        super().__init__(message)


class MildiuAPIClient:
    def __init__(self, config: ClientConfig) -> None:
        self.config = config
        self.signer = HMACSigner(
            config.device_id, config.key_id, config.secret, config.signature_version
        )
        self.http = httpx.Client(
            base_url=config.base_url,
            timeout=config.timeout_seconds,
            verify=config.verify_tls,
            follow_redirects=False,
        )

    def close(self) -> None:
        self.http.close()

    def _send(self, request: httpx.Request) -> dict[str, Any]:
        body = request.read()
        raw_path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
        query = request.url.query.decode("ascii")
        content_type = request.headers.get("content-type", "")
        request.headers.update(
            self.signer.headers(request.method, raw_path, query, content_type, body)
        )
        try:
            response = self.http.send(request)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise RetryableTransmissionError(str(exc)) from exc
        if response.status_code in RETRYABLE_STATUS:
            raise RetryableTransmissionError(
                f"HTTP {response.status_code}: {response.text[:500]}",
                _parse_retry_after(response.headers.get("Retry-After")),
            )
        if response.status_code >= 400:
            raise PermanentTransmissionError(f"HTTP {response.status_code}: {response.text[:1000]}")
        payload = response.json()
        if not payload.get("success", True):
            raise PermanentTransmissionError(str(payload.get("error")))
        return payload.get("data", payload)

    def register(self, manifest: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        request = self.http.build_request(
            "POST",
            "/api/v1/mildiu/sesiones",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        return self._send(request)

    def state(self, session_id: str) -> dict[str, Any]:
        return self._send(
            self.http.build_request("GET", f"/api/v1/mildiu/sesiones/{session_id}/estado")
        )

    def upload(self, session_id: str, file_id: str, path: Path, mime_type: str) -> dict[str, Any]:
        with path.open("rb") as source:
            request = self.http.build_request(
                "POST",
                f"/api/v1/mildiu/sesiones/{session_id}/archivos",
                data={"archivo_id": file_id},
                files={"archivo": (path.name, source, mime_type)},
            )
            return self._send(request)

    def finalize(self, session_id: str) -> dict[str, Any]:
        return self._send(
            self.http.build_request("POST", f"/api/v1/mildiu/sesiones/{session_id}/finalizar")
        )

    def confirmation(self, session_id: str) -> dict[str, Any]:
        return self._send(
            self.http.build_request("GET", f"/api/v1/mildiu/sesiones/{session_id}/confirmacion")
        )


class Synchronizer:
    def __init__(self, config: ClientConfig) -> None:
        self.config = config
        self.queue = TransmissionQueue(config.queue_path)

    def run_once(self) -> int:
        processed = 0
        for row in self.queue.due():
            self._process(dict(row))
            processed += 1
        return processed

    def _process(self, transmission: dict[str, Any]) -> None:
        session_id = transmission["session_id"]
        attempts = int(transmission["attempts"]) + 1
        self.queue.mark_attempt(session_id)
        api = MildiuAPIClient(self.config)
        try:
            manifest = json.loads(Path(transmission["manifest_path"]).read_text(encoding="utf-8"))
            api.register(manifest)
            state = api.state(session_id)
            pending_ids = {item["archivo_id"] for item in state.get("pendientes", [])}
            rejected_ids = {item["archivo_id"] for item in state.get("rechazados", [])}
            manifest_files = {item["archivo_id"]: item for item in manifest["archivos"]}
            local_files = {row["file_id"]: dict(row) for row in self.queue.files(session_id)}
            for file_id in pending_ids | rejected_ids:
                declaration = manifest_files[file_id]
                local = local_files[file_id]
                path = (Path(transmission["session_dir"]) / local["relative_path"]).resolve()
                api.upload(session_id, file_id, path, declaration["mime_type"])
                self.queue.mark_file_confirmed(file_id)
            api.finalize(session_id)
            confirmation = api.confirmation(session_id)
            if confirmation.get("estado") != "COMPLETED" or not confirmation.get(
                "confirmacion_definitiva"
            ):
                raise RetryableTransmissionError("El servidor aun no confirma COMPLETED")
            self.queue.mark_completed(session_id)
        except PermanentTransmissionError as exc:
            self.queue.mark_error(session_id, str(exc), None, permanent=True)
        except RetryableTransmissionError as exc:
            if attempts >= self.config.max_attempts:
                self.queue.mark_error(session_id, str(exc), None, permanent=True)
            else:
                delay = exc.retry_after or min(
                    self.config.max_backoff_seconds,
                    self.config.base_backoff_seconds * (2 ** min(attempts - 1, 12)),
                )
                delay *= random.uniform(0.5, 1.5)
                next_attempt = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
                self.queue.mark_error(session_id, str(exc), next_attempt, permanent=False)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.queue.mark_error(session_id, str(exc), None, permanent=True)
        finally:
            api.close()


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            target = email.utils.parsedate_to_datetime(value)
            return max(0.0, (target - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError):
            return None
