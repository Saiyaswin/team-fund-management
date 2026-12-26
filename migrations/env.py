from alembic import context

from app.core.config import Settings
from app.db.engine import build_engine
from app.db.metadata import metadata


def migrate():
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url="mysql+pymysql://", target_metadata=metadata, literal_binds=True)
    migrate()
else:
    engine = context.config.attributes.get("deployment_engine")
    if engine is None:
        settings = context.config.attributes.get("migration_settings") or Settings()
        engine = build_engine(settings, role="migration")
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata, compare_type=True)
            migrate()
    finally:
        engine.dispose()
