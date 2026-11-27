import secrets

from cryptography.fernet import Fernet


def main() -> None:
    print(f"MILDIU_CREDENTIALS_MASTER_KEY={Fernet.generate_key().decode()}")
    print(f"MILDIU_ADMIN_TOKEN={secrets.token_urlsafe(48)}")


if __name__ == "__main__":
    main()
