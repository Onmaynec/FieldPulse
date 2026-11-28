from contextlib import contextmanager
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from .config import database_url
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = database_url()
IS_SQLITE = make_url(DATABASE_URL).get_backend_name() == "sqlite"
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False} if IS_SQLITE else {},
)
if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def sqlite_fk(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()

def get_db():
    with SessionLocal() as session:
        yield session

@contextmanager
def transaction():
    with SessionLocal.begin() as session:
        yield session
