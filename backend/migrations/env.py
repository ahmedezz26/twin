"""Tells Alembic which database to run the migrations on. Alembic runs this file; we never import it.

The database's address comes from DATABASE_URL. Without it, the local one from compose.yaml is used,
so a command typed on the laptop can't reach another database by accident.
"""

import os

from alembic import context
from sqlalchemy import create_engine

LOCAL_DATABASE_URL = "postgresql://twin:local-only@localhost:5432/twin"

engine = create_engine(os.environ.get("DATABASE_URL") or LOCAL_DATABASE_URL)

with engine.connect() as connection:
    context.configure(connection=connection)
    # All or nothing: if one step fails, the database stays as it was
    with context.begin_transaction():
        context.run_migrations()
