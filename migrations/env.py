from alembic import context
from sqlalchemy import Connection, make_url

from balagh.config import Settings
from balagh.db import open_database
from balagh.models import Base


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


existing_connection = context.config.attributes.get("connection")
if context.is_offline_mode():
    url = make_url(Settings().database_url).set(drivername="postgresql+psycopg")
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif existing_connection is not None:
    migrate(existing_connection)
else:
    engine = open_database(Settings().database_url)
    try:
        with engine.connect() as connection:
            migrate(connection)
    finally:
        engine.dispose()
