from datetime import datetime

from sqlalchemy import DateTime, MetaData, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


NOW = text("now()")
UUID_DEFAULT = text("gen_random_uuid()")
EMPTY_ARRAY = text("'[]'::jsonb")


def one_of(column: str, values: tuple[str, ...]) -> str:
    """SQL for a CHECK constraint: column IN ('a', 'b', ...)."""
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def timestamp(**kw) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=NOW, **kw)
