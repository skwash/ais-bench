"""The adapter contract. One adapter wraps one library behind a common interface.

An adapter does two jobs and nothing else:

- `parse` feeds input lines to the library in its idiomatic streaming style and
  yields each decoded message with the number of the line that completed it.
- `convert` maps one native message to canonical field names and units.

Conversions are allowed only where the library documents the unit. A value that
a library returns in an undocumented or inconsistent unit stays as it is, so the
scorer reports it as wrong.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from importlib import metadata


class ParseFailure:
    """A library raised an error for one message. Adapters never let a library error stop a run."""

    __slots__ = ("error_type", "error_module", "message")

    def __init__(self, error: BaseException) -> None:
        self.error_type = type(error).__name__
        self.error_module = type(error).__module__
        self.message = str(error)[:200]


class Adapter(ABC):
    name: str
    package: str  # Distribution name, used to read the installed version.
    # The checksum modes that the adapter can set. `default` is the library as it ships. A library with a
    # checksum option lists `enforce` too (see `checksum_options` in libraries/<adapter>.toml).
    checksum_modes: tuple[str, ...] = ("default",)

    def __init__(self, checksum: str = "default") -> None:
        if checksum not in self.checksum_modes:
            raise ValueError(f"{self.name} cannot set checksum mode {checksum!r}. It supports {self.checksum_modes}.")
        self.checksum = checksum

    def version(self) -> str:
        return metadata.version(self.package)

    @abstractmethod
    def parse(self, lines: Sequence[bytes]) -> Iterator[tuple[int, object]]:
        """Yield (1-based line number, native message or ParseFailure)."""

    @abstractmethod
    def convert(self, native: object) -> dict:
        """Return canonical fields for a native message."""

    def parse_bulk(self, lines: Sequence[bytes]) -> int:
        """Decode all lines with the library's fastest idiomatic path. Return the message count, without failures."""
        return sum(not isinstance(native, ParseFailure) for _, native in self.parse(lines))

    def record(self, line: int, native: object) -> dict:
        if isinstance(native, ParseFailure):
            return {
                "line": line,
                "error": f"{native.error_type}: {native.message}",
                "error_module": native.error_module,
            }
        try:
            return {"line": line, **self.convert(native)}
        except Exception as error:  # A conversion bug must not look like a library failure.
            return {"line": line, "adapter_error": f"{type(error).__name__}: {error}"[:200]}


ATON_NAME_LENGTH = 20


def split_aton_name(joined: str) -> tuple[str, str]:
    """Split a type 21 name that a library joined with its extension, at the 20-character boundary."""
    return joined[:ATON_NAME_LENGTH].rstrip("@"), joined[ATON_NAME_LENGTH:].rstrip("@")
