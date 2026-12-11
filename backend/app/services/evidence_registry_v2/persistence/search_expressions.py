"""Immutable SQL expressions shared by Registry discovery and its indexes.

Keep this expression in lockstep with
``sql/06_registry_searchable_text_trgm_index_immutable_optional.sql``.
The explicit COALESCE + text concatenation avoids concat_ws(), whose
volatility classification prevents its use in a PostgreSQL expression index.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Text, cast, func, literal_column


def registry_discovery_searchable_text_expression(columns: Sequence[object]):
    """Build the punctuation-normalized descriptor input using immutable ops.

    All inputs are explicitly cast to text and NULL values are normalized to
    empty text.  The indexed and runtime expressions must retain this exact
    column order and separator behavior.
    """
    if not columns:
        raise ValueError("Registry discovery search expression requires columns")

    empty_text = literal_column("''", type_=Text())
    separator = literal_column("' '", type_=Text())
    parts = [func.coalesce(cast(column, Text), empty_text) for column in columns]

    expression = parts[0]
    for part in parts[1:]:
        expression = expression.op("||")(separator).op("||")(part)
    return expression


def registry_discovery_normalized_search_predicate(
    columns: Sequence[object], token: str
):
    """Return the indexable punctuation-insensitive predicate for an ASCII token."""
    normalized_token = str(token or "")
    if not normalized_token or not normalized_token.isascii():
        return None

    searchable_text = registry_discovery_searchable_text_expression(columns)
    pattern = literal_column("'[^a-z0-9]'", type_=Text())
    replacement = literal_column("''", type_=Text())
    flags = literal_column("'g'", type_=Text())
    normalized_text = func.regexp_replace(
        func.lower(searchable_text), pattern, replacement, flags
    )
    return normalized_text.like(f"%{normalized_token}%")
