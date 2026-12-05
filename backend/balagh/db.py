from sqlalchemy import Engine, create_engine, event, make_url, select
from sqlalchemy.orm import Session

from balagh.models import Department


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


def set_private_search_path(connection, _record) -> None:
    autocommit = connection.autocommit
    connection.autocommit = True
    try:
        connection.execute("SET SESSION search_path TO balagh")
    finally:
        connection.autocommit = autocommit


def department_for_category(
    session: Session, municipality_id: str, category: str | None
) -> int | None:
    return session.scalar(
        select(Department.id).where(
            Department.municipality_id == municipality_id, Department.code == category
        )
    )
