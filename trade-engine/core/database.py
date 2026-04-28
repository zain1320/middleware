from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase


class Base(DeclarativeBase):
    pass


_engine = None
SessionLocal = None


def init_db(database_url: str = "sqlite:///./trade_engine.db") -> None:
    global _engine, SessionLocal
    _engine = create_engine(database_url, connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=_engine)


def get_session_factory():
    return SessionLocal
