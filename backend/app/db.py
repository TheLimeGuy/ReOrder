from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.paths import (
    get_data_dir,
    get_default_database_url,
    get_source_project_root,
    is_frozen,
)

PROJECT_ROOT = get_source_project_root()
DEFAULT_DATA_DIR = PROJECT_ROOT / "backend" / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "reorder.db"
DOCUMENTS_DIR = DEFAULT_DATA_DIR / "documents"
FEEDS_DIR = DEFAULT_DATA_DIR / "feeds"
STOCK_IMPORT_DEFAULTS_PATH = DEFAULT_DATA_DIR / "stock_import_defaults.json"
PRICING_SETTINGS_PATH = DEFAULT_DATA_DIR / "pricing_settings.json"
SUPPLIER_CONNECTORS_PATH = DEFAULT_DATA_DIR / "supplier_connectors.json"

if os.environ.get("REORDER_DATA_DIR", "").strip() or is_frozen():
    _active_data_dir = get_data_dir()
    DEFAULT_DATA_DIR = _active_data_dir
    DEFAULT_DB_PATH = _active_data_dir / "reorder.db"
    DOCUMENTS_DIR = _active_data_dir / "documents"
    FEEDS_DIR = _active_data_dir / "feeds"
    STOCK_IMPORT_DEFAULTS_PATH = _active_data_dir / "stock_import_defaults.json"
    PRICING_SETTINGS_PATH = _active_data_dir / "pricing_settings.json"
    SUPPLIER_CONNECTORS_PATH = _active_data_dir / "supplier_connectors.json"


class Base(DeclarativeBase):
    pass


def _default_database_url() -> str:
    return get_default_database_url(db_path=DEFAULT_DB_PATH)


def _build_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite"):
        if ":///" in database_url and ":memory:" not in database_url:
            db_file = Path(database_url.split(":///", 1)[1])
            db_file.parent.mkdir(parents=True, exist_ok=True)
        eng = create_engine(
            database_url,
            connect_args={"check_same_thread": False, "timeout": 5.0},
            future=True,
        )

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return eng

    return create_engine(database_url, pool_pre_ping=True, future=True)


engine: Engine = _build_engine(_default_database_url())
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
_initialized = False


def configure_database(database_url: str, documents_dir: Path | None = None) -> None:
    """Rebind the global SQLAlchemy engine/sessionmaker (used by isolated tests)."""
    global \
        engine, \
        SessionLocal, \
        DOCUMENTS_DIR, \
        FEEDS_DIR, \
        STOCK_IMPORT_DEFAULTS_PATH, \
        PRICING_SETTINGS_PATH, \
        SUPPLIER_CONNECTORS_PATH, \
        _initialized
    engine.dispose()
    engine = _build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    if documents_dir is not None:
        DOCUMENTS_DIR = documents_dir
        FEEDS_DIR = documents_dir.parent / "feeds"
        STOCK_IMPORT_DEFAULTS_PATH = documents_dir.parent / "stock_import_defaults.json"
        PRICING_SETTINGS_PATH = documents_dir.parent / "pricing_settings.json"
        SUPPLIER_CONNECTORS_PATH = documents_dir.parent / "supplier_connectors.json"
    DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
    FEEDS_DIR.mkdir(parents=True, exist_ok=True)
    _initialized = False
    init_db()


def init_db() -> None:
    """Create database tables and document directory if they do not exist."""
    global _initialized
    import app.models  # noqa: F401

    DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
    FEEDS_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if inspector.has_table("order_tickets"):
        cols = {c["name"] for c in inspector.get_columns("order_tickets")}
        if "po_number" not in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE order_tickets ADD COLUMN po_number VARCHAR(64)"))
    for tbl in ("cart_items", "order_ticket_items"):
        if inspector.has_table(tbl):
            cols = {c["name"] for c in inspector.get_columns(tbl)}
            if "is_new_item" not in cols:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN is_new_item BOOLEAN NOT NULL DEFAULT FALSE"))
    if inspector.has_table("order_ticket_items"):
        cols = {c["name"] for c in inspector.get_columns("order_ticket_items")}
        for col_name, col_def in (
            ("sales_order_qty", "INTEGER"),
            ("quoted_unit_price", "REAL"),
            ("sales_order_unit_price", "REAL"),
        ):
            if col_name not in cols:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE order_ticket_items ADD COLUMN {col_name} {col_def}"))
    if inspector.has_table("ticket_documents"):
        cols = {c["name"] for c in inspector.get_columns("ticket_documents")}
        for col_name, col_def in (
            ("label", "VARCHAR(128)"),
            ("reconciliation_mode", "VARCHAR(32)"),
        ):
            if col_name not in cols:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE ticket_documents ADD COLUMN {col_name} {col_def}"))
    _initialized = True


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    if not _initialized:
        init_db()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
