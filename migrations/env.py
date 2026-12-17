from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from memgate.core.config import get_settings
from memgate.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata
url = get_settings().database_url  # from .env (DATABASE_URL)

OPTS = {
    "target_metadata": target_metadata,
    "include_schemas": True,
    "compare_type": True,
}


def run_migrations_offline() -> None:
    context.configure(
        url=url, literal_binds=True, dialect_opts={"paramstyle": "named"}, **OPTS
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as conn:
        context.configure(connection=conn, **OPTS)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
