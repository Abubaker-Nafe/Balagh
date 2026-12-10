from alembic import context
from sqlalchemy import Connection, make_url

import balagh.knowledge_models  # noqa: F401
from balagh.config import Settings
from balagh.db import open_database
from balagh.knowledge_database import KNOWLEDGE_SEARCH_PATH
from balagh.models import Base


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        connection.execute(KNOWLEDGE_SEARCH_PATH)
        context.run_migrations()


existing_connection = context.config.attributes.get("connection")
if context.is_offline_mode():
    settings = Settings()
    url = make_url(settings.database_url).set(drivername="postgresql+psycopg")
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        if settings.database_schema == "balagh":
            context.execute("SET search_path TO balagh")
        context.run_migrations()
elif existing_connection is not None:
    migrate(existing_connection)
else:
    settings = Settings()
    engine = open_database(settings.database_url, settings.database_schema)
    try:
        with engine.connect() as connection:
            migrate(connection)
    finally:
        engine.dispose()
