from alembic import context
from sqlalchemy import engine_from_config, pool
from app.db import Base, DATABASE_URL
from sqlalchemy.engine import make_url
from app import models  # noqa: F401

config = context.config
config.set_main_option("sqlalchemy.url", make_url(DATABASE_URL).render_as_string(hide_password=False).replace("%", "%%"))
target_metadata = Base.metadata

def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online():
    configuration = config.get_section(config.config_ini_section)
    connectable = engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
