from alembic import context
from sqlalchemy import create_engine
from app.db import assert_identity

store = context.config.attributes["store"]

if context.is_offline_mode():
    # The dialect suffices to render SQL without connecting or exposing passwords.
    context.configure(dialect_name="postgresql", transactional_ddl=True, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(store.url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as conn:
            assert_identity(conn, store)
            conn.rollback()
            context.configure(connection=conn, transactional_ddl=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
