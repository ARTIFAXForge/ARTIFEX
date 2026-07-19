from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path


DEFAULT_QUERIES_PATH = (
    Path(__file__).resolve().parents[5] / "database" / "neo4j" / "queries"
)
_QUERY_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


@lru_cache(maxsize=None)
def load_cypher_query(
    name: str,
    queries_path: Path = DEFAULT_QUERIES_PATH,
) -> str:
    if _QUERY_NAME_PATTERN.fullmatch(name) is None:
        raise ValueError(f"Invalid Cypher query name: {name}")
    path = queries_path / f"{name}.cypher"
    if not path.is_file():
        raise FileNotFoundError(f"Cypher query does not exist: {path}")
    query = path.read_text(encoding="utf-8").strip()
    if not query:
        raise ValueError(f"Cypher query is empty: {path}")
    return query


__all__ = ["DEFAULT_QUERIES_PATH", "load_cypher_query"]
