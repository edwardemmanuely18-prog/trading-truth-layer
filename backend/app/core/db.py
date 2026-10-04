from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import settings


# ============================================================
# DATABASE ENGINE CONFIGURATION
# ============================================================
#
# Production policy:
# - PostgreSQL connections are explicit psycopg 3 connections.
# - pool_pre_ping validates pooled connections before checkout.
# - pool_recycle bounds the lifetime of pooled sockets.
# - TCP keepalives reduce silent stale-socket accumulation.
# - The pool is bounded.
# - Individual Session failures never dispose the shared application Engine.
# ============================================================

configured_url = make_url(settings.DATABASE_URL)

if configured_url.drivername in {
    "postgres",
    "postgresql",
    "postgresql+psycopg2",
}:
    # The environment contains both psycopg 3 and psycopg2. The production
    # PostgreSQL driver is therefore made explicit at the SQLAlchemy boundary.
    configured_url = configured_url.set(
        drivername="postgresql+psycopg",
    )

database_url = configured_url

connect_args: dict[str, object] = {}

if database_url.drivername.startswith("sqlite"):
    connect_args = {
        "check_same_thread": False,
    }

elif database_url.drivername.startswith("postgresql"):
    connect_args = {
        "connect_timeout": 10,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }

engine_kwargs: dict[str, object] = {
    "connect_args": connect_args,

    # First-line protection against stale/terminated pooled sockets.
    "pool_pre_ping": True,

    # Keep pooled connections bounded in age without excessive churn.
    "pool_recycle": 300,

    # Return checked-in connections in a clean transaction state.
    "pool_reset_on_return": "rollback",

    "future": True,
}

if database_url.drivername.startswith("postgresql"):
    # 5 base connections + 10 overflow = 15 maximum physical connections
    # from this process under the current application workload.
    engine_kwargs.update(
        pool_size=5,
        max_overflow=10,
        pool_timeout=15,
        pool_use_lifo=True,
    )

engine = create_engine(
    database_url,
    **engine_kwargs,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    """
    FastAPI database-session dependency.

    Each request receives its own SQLAlchemy Session. Connection validation
    belongs to the Engine/pool, while bounded reconnect handling belongs to
    idempotent persistence reads. This dependency does not dispose the shared
    Engine on request completion.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
