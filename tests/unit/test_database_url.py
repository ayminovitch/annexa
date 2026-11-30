import pytest

from annexa.config.settings import Settings, normalise_database_url


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            "postgresql://owner:secret@ep-cool-1.eu-central-1.aws.neon.tech/neondb"
            "?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://owner:secret@ep-cool-1.eu-central-1.aws.neon.tech/neondb"
            "?ssl=require",
        ),
        (
            "postgres://u:p@db.example:5432/annexa",
            "postgresql+asyncpg://u:p@db.example:5432/annexa",
        ),
        (
            "postgresql+asyncpg://u:p@localhost:5432/annexa?ssl=require",
            "postgresql+asyncpg://u:p@localhost:5432/annexa?ssl=require",
        ),
        ("sqlite+aiosqlite:///tmp/x.db", "sqlite+aiosqlite:///tmp/x.db"),
    ],
)
def test_connection_strings_from_hosts_are_made_async(given: str, expected: str) -> None:
    assert normalise_database_url(given) == expected


def test_settings_normalise_the_database_url() -> None:
    settings = Settings(database_url="postgres://u:p@db.example/annexa?sslmode=verify-full")
    assert settings.database_url == "postgresql+asyncpg://u:p@db.example/annexa?ssl=verify-full"
