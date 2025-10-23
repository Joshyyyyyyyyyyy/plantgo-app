import os
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session


DEFAULT_DB_URL = "sqlite:///plantgo.db"


def _build_engine(db_url: str | None = None) -> Engine:
	url = db_url or os.getenv("DATABASE_URL") or DEFAULT_DB_URL
	connect_args = {}
	if url.startswith("sqlite"):
		# needed for SQLite with threads (Flask dev server)
		connect_args = {"check_same_thread": False}
	return create_engine(url, echo=False, future=True, connect_args=connect_args)


engine: Engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)


def init_db(Base) -> None:
	"""Create tables if they do not exist."""
	Base.metadata.create_all(bind=engine)


@contextmanager
def get_session() -> Iterator[Session]:
	session = SessionLocal()
	try:
		yield session
		session.commit()
	except Exception:
		session.rollback()
		raise
	finally:
		session.close()
