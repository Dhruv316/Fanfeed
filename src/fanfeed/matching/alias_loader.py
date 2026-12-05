"""The async alias loader (A08 part 4.1): the alias table in, a ready matcher out.

`load_alias_matcher(conn)` reads every alias row through the repository function `list_aliases`
and returns an `AliasMatcher` (A08 part 2.2) built from them. That is all it does:
- it performs no other I/O (no file, no network, no other query);
- it keeps nothing between calls: no cache, no global, so EVERY call reads the database again
  and a changed table shows in the next matcher;
- it catches nothing. The matcher's own errors (`EmptyAliasKeyError`, `AmbiguousAliasError`)
  and the database errors of `list_aliases` leave unchanged, so a table that cannot be used is
  never hidden or repaired here.

Like the repository functions it takes an open connection, so the caller decides the
transaction (use `Database.connection()`).
"""

from fanfeed.db.repositories import Connection, list_aliases
from fanfeed.matching.alias_matcher import AliasMatcher


async def load_alias_matcher(conn: Connection) -> AliasMatcher:
    """A new matcher built from the alias rows that the database holds right now."""
    rows = await list_aliases(conn)
    return AliasMatcher(rows)
