from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from sqlmodel import SQLModel

# Import all models so SQLModel.metadata is populated
import app.models.audit  # noqa: F401
import app.models.module  # noqa: F401
import app.models.pending_asset_deletion  # noqa: F401
import app.models.role  # noqa: F401
import app.models.saas  # noqa: F401
import app.models.user  # noqa: F401
import app.modules.commerce.batches.models  # noqa: F401
import app.modules.commerce.categories.models  # noqa: F401
import app.modules.commerce.channels.models  # noqa: F401
import app.modules.commerce.product_masters.models  # noqa: F401
import app.modules.commerce.products.models  # noqa: F401
import app.modules.commerce.rounds.models  # noqa: F401
import app.modules.commerce.sales.models  # noqa: F401
import app.modules.commerce.storage_locations.models  # noqa: F401
import app.modules.tasks.models  # noqa: F401
from alembic import context

# Import settings
from app.core.config import settings

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Set the sqlalchemy.url in the config object from settings.
# DDL (CREATE INDEX CONCURRENTLY, RLS, triggers) may require a more privileged
# role than the runtime app; prefer MIGRATION_DATABASE_URL when provided.
_migration_url = settings.MIGRATION_DATABASE_URL or settings.DATABASE_URL
config.set_main_option("sqlalchemy.url", _migration_url)

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = SQLModel.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def include_object(
    object: object,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: object,
) -> bool:
    """Exclude GIN trigram indexes created by raw SQL from autogenerate.

    They are declared in a migration with ``postgresql_using="gin"`` and
    ``gin_trgm_ops``, which SQLModel models do not express, so autogenerate
    would otherwise emit spurious ``remove_index`` operations.
    """
    if type_ == "index" and name and name.endswith("_trgm"):
        return False
    return True


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
