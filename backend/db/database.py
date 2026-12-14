from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import settings


engine: Engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


class Database:
    def is_connected(self) -> bool:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True

    def get_session(self) -> Generator[Session, None, None]:
        with SessionLocal() as session:
            yield session


database = Database()


def get_database_session() -> Generator[Session, None, None]:
    yield from database.get_session()


def check_database_connection() -> None:
    database.is_connected()


def _ensure_owner_key_schema(target_engine: Engine) -> None:
    """Idempotently add owner_key column and index on existing conversation_sessions tables."""
    inspector = inspect(target_engine)
    if "conversation_sessions" not in inspector.get_table_names():
        return

    existing_cols = {col["name"] for col in inspector.get_columns("conversation_sessions")}
    dialect_name = target_engine.dialect.name
    with target_engine.begin() as conn:
        if dialect_name == "postgresql":
            conn.execute(
                text("ALTER TABLE conversation_sessions ADD COLUMN IF NOT EXISTS owner_key VARCHAR(80)")
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_conversation_sessions_owner_key "
                    "ON conversation_sessions (owner_key)"
                )
            )
        else:
            if "owner_key" not in existing_cols:
                conn.execute(
                    text("ALTER TABLE conversation_sessions ADD COLUMN owner_key VARCHAR(80)")
                )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_conversation_sessions_owner_key "
                    "ON conversation_sessions (owner_key)"
                )
            )


def initialize_database(target_engine: Engine | None = None) -> None:
    from db.models import Base

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    _ensure_owner_key_schema(eng)


def close_database() -> None:
    engine.dispose()
