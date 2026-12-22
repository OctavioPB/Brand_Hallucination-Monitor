"""PostgreSQL connection string helper."""
import re


def libpq_dsn(url: str) -> str:
    """Drop the SQLAlchemy driver suffix, which ``psycopg2.connect`` rejects."""
    return re.sub(r"^postgres(?:ql)?\+\w+://", "postgresql://", url)
