import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine

from app.core.config import Settings
from app.db.postgresql import PostgreSQLConfigurationError, validate_postgresql


def test_settings_reject_non_postgresql_database() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url="sqlite:///quinualert.sqlite3")


def test_settings_reject_example_password_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            database_url="postgresql+psycopg://quinualert:quinualert@localhost/quinualert",
        )


def test_database_validator_rejects_other_dialects_before_connecting() -> None:
    engine = create_engine("sqlite://")
    with pytest.raises(PostgreSQLConfigurationError):
        validate_postgresql(engine)
