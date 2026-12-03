"""Library DOI identity, including aliases retained after manual merges."""
from sqlalchemy import exists, func, or_, select
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import TableValuedAlias
from typing import Any

from app.models import LibraryRecord


def json_text_values(db: Session, column: Any, alias: str) -> TableValuedAlias:
    """Expand JSON string arrays with the correct function and column alias."""
    if db.get_bind().dialect.name == "postgresql":
        return func.json_array_elements_text(column).table_valued("value").render_derived(name=alias)
    return func.json_each(column).table_valued("value").alias(alias)


def doi_matches(doi: str, db: Session) -> ColumnElement[bool]:
    aliases = json_text_values(db, LibraryRecord.alternate_dois, "doi_aliases")
    return or_(LibraryRecord.doi == doi, exists(select(1).select_from(aliases).where(aliases.c.value == doi)))
