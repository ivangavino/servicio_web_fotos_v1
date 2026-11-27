import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ClientConfig:
    base_url: str
    device_id: str
    key_id: str
    secret: str
    queue_path: Path = Path("./mildiu_queue.sqlite3")
    signature_version: str = "QA-HMAC-SHA256-V1"
    timeout_seconds: float = 60.0
    verify_tls: bool | str = True
    max_attempts: int = 20
    base_backoff_seconds: float = 2.0
    max_backoff_seconds: float = 3600.0
    retention_days: int = 30

    @classmethod
    def from_env(cls) -> "ClientConfig":
        missing = [
            name
            for name in (
                "QUINUALERT_URL",
                "QUINUALERT_DEVICE_ID",
                "QUINUALERT_KEY_ID",
                "QUINUALERT_SECRET",
            )
            if not os.getenv(name)
        ]
        if missing:
            raise RuntimeError(f"Faltan variables requeridas: {', '.join(missing)}")
        ca_bundle = os.getenv("QUINUALERT_CA_BUNDLE")
        return cls(
            base_url=os.environ["QUINUALERT_URL"].rstrip("/"),
            device_id=os.environ["QUINUALERT_DEVICE_ID"],
            key_id=os.environ["QUINUALERT_KEY_ID"],
            secret=os.environ["QUINUALERT_SECRET"],
            queue_path=Path(os.getenv("QUINUALERT_QUEUE_PATH", "./mildiu_queue.sqlite3")),
            verify_tls=ca_bundle or True,
            timeout_seconds=float(os.getenv("QUINUALERT_TIMEOUT_SECONDS", "60")),
            max_attempts=int(os.getenv("QUINUALERT_MAX_ATTEMPTS", "20")),
            retention_days=int(os.getenv("QUINUALERT_RETENTION_DAYS", "30")),
        )
