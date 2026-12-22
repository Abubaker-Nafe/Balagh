# Database connection construction and shared catalog lookups for both the API and Worker.
from sqlalchemy import Engine, create_engine, event, make_url, select
from sqlalchemy.orm import Session

from balagh.models import ReportCategory


# Create the SQLAlchemy engine using the configured database URL and private schema when requested.
def open_database(database_url: str, database_schema: str | None = None) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("Balagh requires a PostgreSQL database URL.")
    if database_schema == "balagh":
        sslmode = url.query.get("sslmode", "require")
        if sslmode not in ("require", "verify-ca", "verify-full"):
            raise ValueError("Supabase requires sslmode=require or stronger.")
        url = url.update_query_dict({"sslmode": sslmode})
    engine = create_engine(
        url.set(drivername="postgresql+psycopg"),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    if database_schema == "balagh":
        event.listen(engine, "connect", set_private_search_path, insert=True)
    return engine


# Restrict database resolution to the intended schema for application connections.
def set_private_search_path(connection, _record) -> None:
    autocommit = connection.autocommit
    connection.autocommit = True
    try:
        connection.execute("SET SESSION search_path TO balagh")
    finally:
        connection.autocommit = autocommit


def department_for_category(
    session: Session, municipality_id: str, category: str | None, *, lock: bool = False,
) -> int | None:
    entry = find_category(session, municipality_id, category, lock=lock)
    return entry.department_id if entry else None


# Look up the municipality's category record used for current configuration and workflow decisions.
def find_category(
    session: Session, municipality_id: str, code: str | None, *, lock: bool = False,
) -> ReportCategory | None:
    query = select(ReportCategory).where(
        ReportCategory.municipality_id == municipality_id, ReportCategory.code == code,
    )
    return session.scalar(query.with_for_update(read=True) if lock else query)


# Read the municipality's configured category catalog for intake and staff forms.
def municipal_categories(
    session: Session, municipality_id: str, *, active_only: bool = False
) -> list[ReportCategory]:
    query = select(ReportCategory).where(ReportCategory.municipality_id == municipality_id)
    if active_only:
        query = query.where(ReportCategory.active.is_(True))
    return list(session.scalars(query.order_by(ReportCategory.id)))
