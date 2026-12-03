"""Library DOI identity, including aliases retained after manual merges."""
from sqlalchemy import exists, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.models import LibraryRecord


def doi_matches(doi: str) -> ColumnElement[bool]:
    aliases = func.json_each(LibraryRecord.alternate_dois).table_valued("value").alias("doi_aliases")
    return or_(LibraryRecord.doi == doi, exists(select(1).select_from(aliases).where(aliases.c.value == doi)))
