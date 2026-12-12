from alembic import context

from app.config import get_settings
from app.db import Base, database

settings = get_settings()


def migrate():
    if context.is_offline_mode():
        url = settings.database_url.replace("postgresql://", "postgresql+psycopg://", 1)
        context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine, _ = database(settings.database_url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


migrate()
