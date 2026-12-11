from alembic import context

from app.storage.database import make_engine
from app.storage.models import Base

engine = context.config.attributes.get("engine")
if engine is None:
    engine = make_engine()
with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()
