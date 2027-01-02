"""Layer: domain.
Role: Accept a SQL text only when it is one read of the whitelisted views, built from known words.
Depends on: the standard library.

This is the second barrier. The first is the database role, which holds SELECT on the views and
nothing else (adapters/outbound/pg_job_database.py). Everything not named here is refused, so a
new SQL feature is closed until someone adds it.
"""

from __future__ import annotations

import re

MAX_SQL_CHARS = 2000

VIEWS: dict[str, tuple[str, ...]] = {
    "jobs": (
        "job_id",
        "title",
        "company",
        "location",
        "language",
        "source",
        "published_at",
        "deadline",
        "captured_at",
    ),
    "applications": ("application_id", "job_id", "status", "created_at", "updated_at"),
}

_KEYWORDS = frozenset(
    """
    all and any as asc between by case cast cross current_date current_timestamp date day desc
    distinct else end exists false filter first from full group having ilike in inner interval is
    join last left like limit month not null nulls offset on or order outer over partition right
    select then timestamp true union intersect except using week when where with year text integer
    numeric
    """.split()
)
_FUNCTIONS = frozenset(
    """
    abs avg coalesce count date_part date_trunc greatest least length lower max min nullif
    rank row_number round string_agg sum trim upper
    """.split()
)
# PostgreSQL evaluates these without parentheses, so an alias of the same name must not make one
# of them a known word.
_SESSION_VALUES = frozenset(
    """
    current_catalog current_role current_schema current_time current_user localtime localtimestamp
    session_user system_user user
    """.split()
)
# The only types after "::" or in CAST. Others, such as regrole, turn a number into a name.
_TYPES = frozenset("text integer numeric date timestamp".split())
# Words that may stand before "(" without being a function.
_BEFORE_PARENTHESIS = frozenset(
    """
    all and any as between by case cast cross distinct else except exists filter from full group
    having in inner intersect is join left like ilike limit not offset on or order outer over
    right select then union using when where with
    """.split()
)

_TOKEN = re.compile(
    r"(?P<space>\s+)"
    r"|(?P<string>'(?:[^'\\]|'')*')"
    r"|(?P<number>\d+(?:\.\d+)?)"
    r"|(?P<word>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<cast>::)"
    r"|(?P<symbol><>|!=|<=|>=|\|\||[(),.*=<>+\-/%])"
)


class UnsafeSql(Exception):
    """The text is not a plain read of the whitelisted views."""


def _tokens(sql: str) -> list[tuple[str, str]]:
    found, position = [], 0
    while position < len(sql):
        match = _TOKEN.match(sql, position)
        if match is None:
            raise UnsafeSql(f"character not allowed: {sql[position]!r}")
        position = match.end()
        kind = match.lastgroup
        if kind != "space":
            text = match.group()
            found.append((kind, text.lower() if kind == "word" else text))
    return found


def _closing(tokens: list[tuple[str, str]], opening: int) -> int:
    depth = 0
    for index in range(opening, len(tokens)):
        depth += {"(": 1, ")": -1}.get(tokens[index][1], 0)
        if depth == 0:
            return index
    raise UnsafeSql("parentheses do not match")


def check_sql(sql: str) -> str:
    """Return the statement without a final semicolon, or raise UnsafeSql."""
    if not isinstance(sql, str) or not sql.strip():
        raise UnsafeSql("empty statement")
    if len(sql) > MAX_SQL_CHARS:
        raise UnsafeSql("statement is too long")
    text = sql.strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    # Comments hide words from a reader, and no generated query needs one.
    without_strings = re.sub(r"'(?:[^']|'')*'", "''", text)
    if "--" in without_strings or "/*" in without_strings:
        raise UnsafeSql("comments are not allowed")
    tokens = _tokens(text)
    if not tokens or tokens[0][1] not in ("select", "with"):
        raise UnsafeSql("only SELECT, or WITH ... SELECT, is allowed")
    words = [value for _, value in tokens]
    depth = 0
    for word in words:
        depth += {"(": 1, ")": -1}.get(word, 0)
        # A ")" too early would close the wrapper the executor puts around the statement.
        if depth < 0:
            break
    if depth:
        raise UnsafeSql("parentheses do not match")

    columns = {column for names in VIEWS.values() for column in names}
    ctes = {
        value
        for index, (kind, value) in enumerate(tokens)
        if kind == "word" and words[index + 1 : index + 3] == ["as", "("]
    }
    relations = set(VIEWS) | ctes
    aliases = set()
    for index, (kind, value) in enumerate(tokens):
        if kind != "word" or value in _KEYWORDS or value in _FUNCTIONS or index == 0:
            continue
        before = words[index - 1]
        if before == "as" or before == ")" or before in relations:
            aliases.add(value)

    _check_types(tokens)
    known = _KEYWORDS | _FUNCTIONS | columns | relations | aliases
    for index, (kind, value) in enumerate(tokens):
        if kind != "word":
            continue
        # Every system catalog starts with pg_, and they need no schema name to be reached.
        if value.startswith("pg_") or value == "information_schema":
            raise UnsafeSql(f"system objects are not allowed: {value}")
        if value in _SESSION_VALUES:
            raise UnsafeSql(f"session values are not allowed: {value}")
        if value not in known:
            raise UnsafeSql(f"not a known word, view, or column: {value}")
        following = words[index + 1] if index + 1 < len(words) else ""
        if following == "(" and value not in _FUNCTIONS and value not in _BEFORE_PARENTHESIS:
            raise UnsafeSql(f"function not allowed: {value}")
        if value in ("from", "join"):
            _check_relation(tokens, index + 1, relations, words[index - 1])
    return text


def _check_types(tokens: list[tuple[str, str]]) -> None:
    """A type name is not an alias: refuse every type that is not listed, however it is written."""
    openers: list[str] = []
    for index, (kind, value) in enumerate(tokens):
        previous = tokens[index - 1] if index else ("", "")
        following = tokens[index + 1][1] if index + 1 < len(tokens) else ""
        if value == "(":
            openers.append(previous[1])
        elif value == ")" and openers:
            openers.pop()
        elif kind == "cast" or (value == "as" and openers[-1:] == ["cast"]):
            if following not in _TYPES:
                raise UnsafeSql(f"type not allowed: {following}")
        elif kind == "string" and previous[0] == "word" and previous[1] not in _KEYWORDS:
            # "regrole '10'" is a cast too.
            raise UnsafeSql(f"type not allowed: {previous[1]}")


# Words that end a FROM list.
_AFTER_FROM = frozenset("where group order having limit offset union intersect except".split())


def _check_no_comma_join(words: list[str], start: int) -> None:
    depth = 0
    for word in words[start:]:
        depth += {"(": 1, ")": -1}.get(word, 0)
        if depth < 0 or (depth == 0 and word in _AFTER_FROM):
            return
        if depth == 0 and word == ",":
            raise UnsafeSql("use JOIN ... ON, not a comma between tables")


def _check_relation(
    tokens: list[tuple[str, str]], start: int, relations: set[str], before: str
) -> None:
    """What follows FROM or JOIN: a view, a CTE, or a subquery, with no schema name."""
    words = [value for _, value in tokens]
    if before == "distinct":
        raise UnsafeSql("IS DISTINCT FROM is not supported")
    if start >= len(words):
        raise UnsafeSql("FROM needs a view")
    if words[start] == "(":
        end = _closing(tokens, start)
        if words[start + 1 : start + 2] not in (["select"], ["with"]):
            raise UnsafeSql("only a subquery may stand in parentheses after FROM")
    elif words[start] in relations:
        end = start
    else:
        raise UnsafeSql(f"only the views {', '.join(sorted(VIEWS))} can be read")
    if words[end + 1 : end + 2] == ["."]:
        raise UnsafeSql("a schema name is not allowed")
    _check_no_comma_join(words, start)
