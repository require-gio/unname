"""Surrogates that the files of an entry share before a save stores them.

Each file is masked on its own, and which surrogate a value gets depends on the file: on the
language of the paragraph, on the other values in it and on the spelling. The vault stores only
one surrogate per value, so the files have to agree. The first one that shows the value
decides, in a preview as well as in a save.

Only tokens and surrogates are remembered, no clear values, and only in memory.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Final

from .vault import PendingMapping, normalize_value, telling_parts


def _compact(value: str) -> str:
    return "".join(normalize_value(value).split())


class Originals:
    """Values that a new surrogate should not contain.

    They are read when the first surrogate is checked. Most previews need no new one.
    """

    def __init__(self, findings: Iterable[tuple[str, str]] = ()) -> None:
        """``findings``: entity type and text."""

        self._findings = findings

    @cached_property
    def _values(self) -> frozenset[str]:
        # A single character would rule out almost every invented value.
        return frozenset(
            compact
            for entity_type, value in self._findings
            for part in telling_parts(entity_type, value)
            if len(compact := _compact(part)) > 1
        )

    @cached_property
    def _lengths(self) -> frozenset[int]:
        return frozenset(map(len, self._values))

    def appear_in(self, surrogate: str) -> bool:
        # Look up the parts of the value instead of testing every original: a table
        # can have tens of thousands of them.
        compact = _compact(surrogate)
        return any(
            compact[start : start + length] in self._values
            for length in self._lengths
            for start in range(len(compact) - length + 1)
        )


@dataclass(frozen=True, slots=True)
class SharedSurrogates:
    """What the entry means for the surrogates of one file."""

    #: Token → surrogate that this file has to use as well.
    fixed: Mapping[str, str] = field(default_factory=dict, repr=False)
    #: Token → surrogate that only the last preview of this file shows. It stays unless a
    #: value that was found or marked since then appears in it.
    own: Mapping[str, str] = field(default_factory=dict, repr=False)
    #: What was found in the files of the entry. A new surrogate avoids it.
    originals: Originals = field(default_factory=Originals, repr=False)


#: For a text without an entry.
NOT_SHARED: Final = SharedSurrogates()


class EntrySurrogates:
    """The surrogates that each file of an entry showed last."""

    def __init__(self) -> None:
        #: Hold it from reading the choices until ``remember``. Two files that are masked at
        #: the same time would otherwise choose independently of each other.
        self.lock = threading.RLock()
        self._by_file: dict[str, dict[str, str]] = {}

    def for_preview(self, file_id: str, originals: Originals) -> SharedSurrogates:
        """What the other files show is fixed, as their previews are not computed again."""

        return SharedSurrogates(
            fixed=self._merged(without=file_id),
            own=self._by_file.get(file_id, {}),
            originals=originals,
        )

    def for_save(self, originals: Originals) -> SharedSurrogates:
        """A save writes what the previews show, including the one of the file itself."""

        return SharedSurrogates(fixed=self._merged(), originals=originals)

    def remember(self, file_id: str, pending: Iterable[PendingMapping]) -> None:
        """Replace what the file showed before."""

        # The latest choice moves to the end and wins in ``_merged``. Two files only differ if
        # another entry has stored the earlier surrogate for a different value meanwhile.
        self._by_file.pop(file_id, None)
        self._by_file[file_id] = {
            item.token: item.surrogate for item in pending if item.surrogate is not None
        }

    def _merged(self, *, without: str | None = None) -> dict[str, str]:
        merged: dict[str, str] = {}
        for file_id, surrogates in self._by_file.items():
            if file_id != without:
                merged.update(surrogates)
        return merged
