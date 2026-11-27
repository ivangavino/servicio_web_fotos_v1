import argparse
import json
import os
from pathlib import Path

from raspberry_client.client import Synchronizer
from raspberry_client.config import ClientConfig
from raspberry_client.queue import TransmissionQueue


def main() -> None:
    parser = argparse.ArgumentParser(description="Cliente de transmision de mildiu QuinuAlert")
    subparsers = parser.add_subparsers(dest="command", required=True)
    enqueue = subparsers.add_parser("enqueue", help="Agrega una sesion local a la cola")
    enqueue.add_argument("session_dir", type=Path)
    subparsers.add_parser("sync", help="Procesa una ronda de transmisiones pendientes")
    subparsers.add_parser("status", help="Muestra el estado de la cola")
    args = parser.parse_args()
    queue_path = Path(os.getenv("QUINUALERT_QUEUE_PATH", "./mildiu_queue.sqlite3"))
    queue = TransmissionQueue(queue_path)
    if args.command == "enqueue":
        print(queue.enqueue(args.session_dir))
    elif args.command == "sync":
        config = ClientConfig.from_env()
        print(f"Procesadas: {Synchronizer(config).run_once()}")
    elif args.command == "status":
        print(json.dumps(queue.status(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
