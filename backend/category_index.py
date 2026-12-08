"""The category list in memory: a read-only index over the rows of the `categories` table.

Pure (no database): build it from rows and ask. Code finds categories by `id` or `key`, never by matching a name for
logic; `resolve` is the one place names turn into categories, for older apps that still send English names.
"""
from dataclasses import dataclass
from typing import Collection, Dict, Iterable, List, Mapping, Optional

from category_defaults import TRANSFER_KEYS

_TRANSFER_SUBS = frozenset(TRANSFER_KEYS.values())
_TRANSFER_MAINS = frozenset(k.split("/")[0] for k in TRANSFER_KEYS.values())


@dataclass(frozen=True)
class Category:
    id: str
    type: str
    parent_id: Optional[str]
    name: str
    name_my: Optional[str]
    position: int
    hidden: bool
    icon: Optional[str]
    key: Optional[str]


def _category(row: Mapping) -> Category:
    return Category(id=row["id"], type=row["type"], parent_id=row["parent_id"], name=row["name"],
                    name_my=row.get("name_my"), position=row["position"], hidden=bool(row["hidden"]),
                    icon=row.get("icon"), key=row.get("key"))


def _order(c: Category):
    return c.position, c.id


class CategoryIndex:
    def __init__(self, rows: Iterable[Mapping]):
        cats = [_category(r) for r in rows]
        self._by_id: Dict[str, Category] = {c.id: c for c in cats}
        self._by_key: Dict[str, Category] = {c.key: c for c in cats if c.key}
        self._mains: Dict[str, List[Category]] = {}
        self._subs: Dict[str, List[Category]] = {}
        for c in sorted(cats, key=_order):
            if c.parent_id is None:
                self._mains.setdefault(c.type, []).append(c)
            else:
                self._subs.setdefault(c.parent_id, []).append(c)

    def get(self, category_id: Optional[str]) -> Optional[Category]:
        return self._by_id.get(category_id) if category_id else None

    def by_key(self, key: str) -> Category:
        return self._by_key[key]

    def main_of(self, category_id: str) -> Category:
        """The main category of a sub (a main returns itself). KeyError for an unknown id."""
        c = self._by_id[category_id]
        return self._by_id[c.parent_id] if c.parent_id else c

    def is_transfer(self, category_id: str) -> bool:
        c = self._by_id[category_id]
        return c.key in _TRANSFER_SUBS or c.key in _TRANSFER_MAINS

    def selectable(self, category_id: Optional[str]) -> bool:
        """Can a person pick it: not hidden, its main not hidden, not a built-in transfer category."""
        c = self.get(category_id)
        if c is None:
            return False
        return not (c.hidden or self.main_of(c.id).hidden or self.is_transfer(c.id))

    def all_of(self, type_: str) -> List[Category]:
        """Every category of a type, mains and subs, hidden and transfer ones included."""
        return [c for c in self._by_id.values() if c.type == type_]

    def subs_of(self, main_id: str, include_hidden: bool = False) -> List[Category]:
        return [s for s in self._subs.get(main_id, []) if include_hidden or not s.hidden]

    def tree(self, type_: str, include_hidden: bool) -> List[Category]:
        """The mains of a type in order (the built-in transfer main is never in it)."""
        return [m for m in self._mains.get(type_, [])
                if m.key not in _TRANSFER_MAINS and (include_hidden or not m.hidden)]

    def visible_tree(self, type_: str) -> Dict[str, List[str]]:
        """{main name: [sub names]} of what a person can pick, in order. A main with nothing to pick is left out."""
        out: Dict[str, List[str]] = {}
        for m in self.tree(type_, include_hidden=False):
            subs = [s.name for s in self.subs_of(m.id) if self.selectable(s.id)]
            if subs:
                out[m.name] = subs
        return out

    def resolve(self, type_: str, main: str, sub: Optional[str], prefer: Collection[str] = ()) -> Optional[Category]:
        """The category with these English names (case-insensitive, exact); sub None or blank gives the main.
        Hidden and transfer categories are included. A match whose id is in `prefer` wins (what an edited budget
        already has), then a pickable one over one that is not; among equals the first by position, then id."""
        want_main = (main or "").strip().lower()
        want_sub = (sub or "").strip().lower()
        if not want_main:
            return None
        found = []
        for m in self._mains.get(type_, []):
            if m.name.strip().lower() != want_main:
                continue
            if not want_sub:
                found.append((m, m))
                continue
            found += [(m, s) for s in self._subs.get(m.id, []) if s.name.strip().lower() == want_sub]
        if not found:
            return None
        return min(found, key=lambda p: (p[1].id not in prefer, not self.selectable(p[1].id),
                                         _order(p[0]), _order(p[1])))[1]

    def label(self, category_id: str, sep: str = " > ") -> str:
        """"Main > Sub", or "Main" for a main."""
        c = self._by_id[category_id]
        return c.name if c.parent_id is None else f"{self._by_id[c.parent_id].name}{sep}{c.name}"
