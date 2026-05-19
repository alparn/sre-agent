"""Read Obsidian-compatible Markdown notes and resolve wikilinks."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

WIKILINK_PATTERN = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")


class VaultReadError(Exception):
    """Base error for vault read failures."""


class VaultPathError(VaultReadError):
    """Raised when a note path escapes the configured vault root."""


class VaultNote(BaseModel):
    """A Markdown note loaded from the vault."""

    model_config = ConfigDict(extra="forbid")

    path: str
    title: str
    content: str
    links: list[str] = Field(default_factory=list)
    linked_notes: dict[str, str] = Field(default_factory=dict)


class VaultReader:
    """Filesystem reader for human-editable Obsidian vault notes."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def ensure_exists(self) -> None:
        """Create the vault root if it does not exist."""

        self.root.mkdir(parents=True, exist_ok=True)

    def list_notes(self) -> list[str]:
        """Return all Markdown notes as POSIX paths relative to the vault root."""

        self.ensure_exists()
        return [self._relative_path(path) for path in self.iter_note_paths()]

    def iter_note_paths(self) -> list[Path]:
        """Return all Markdown note paths under the vault root."""

        if not self.root.exists():
            return []
        return sorted(path for path in self.root.rglob("*.md") if path.is_file())

    def read_note(
        self,
        reference: str | Path,
        *,
        include_linked: bool = False,
        max_link_depth: int = 1,
    ) -> VaultNote:
        """Read a note by relative path, filename stem, or Obsidian wikilink target."""

        path = self.resolve_note(reference)
        if path is None:
            msg = f"Vault note '{reference}' was not found"
            raise FileNotFoundError(msg)

        return self._read_path(
            path,
            include_linked=include_linked,
            max_link_depth=max_link_depth,
            seen={path},
        )

    def resolve_note(self, reference: str | Path) -> Path | None:
        """Resolve a note reference to an absolute path inside the vault."""

        reference_text = str(reference).strip()
        if not reference_text:
            return None

        candidate = self._candidate_path(reference_text)
        if candidate.exists() and candidate.is_file():
            return candidate

        link_target = self.resolve_wikilink(reference_text)
        if link_target is not None:
            return link_target

        return None

    def resolve_wikilink(self, link: str) -> Path | None:
        """Resolve an Obsidian wikilink target by note stem, title, or relative path."""

        normalized = self._normalize_link(link)
        if not normalized:
            return None

        index = self._build_link_index()
        return index.get(normalized) or index.get(normalized.lower())

    @staticmethod
    def extract_wikilinks(content: str) -> list[str]:
        """Extract unique wikilink targets while preserving document order."""

        links: list[str] = []
        seen: set[str] = set()
        for match in WIKILINK_PATTERN.finditer(content):
            link = VaultReader._normalize_link(match.group(1))
            if link and link not in seen:
                seen.add(link)
                links.append(link)
        return links

    def load_linked_notes(self, reference: str | Path, *, max_depth: int = 1) -> dict[str, str]:
        """Load linked note contents keyed by relative path."""

        note = self.read_note(reference, include_linked=True, max_link_depth=max_depth)
        return note.linked_notes

    def _read_path(
        self,
        path: Path,
        *,
        include_linked: bool,
        max_link_depth: int,
        seen: set[Path],
    ) -> VaultNote:
        content = path.read_text(encoding="utf-8")
        links = self.extract_wikilinks(content)
        linked_notes: dict[str, str] = {}

        if include_linked and max_link_depth > 0:
            for link in links:
                linked_path = self.resolve_wikilink(link)
                if linked_path is None or linked_path in seen:
                    continue
                linked = self._read_path(
                    linked_path,
                    include_linked=True,
                    max_link_depth=max_link_depth - 1,
                    seen=seen | {linked_path},
                )
                linked_notes[linked.path] = linked.content
                linked_notes.update(linked.linked_notes)

        return VaultNote(
            path=self._relative_path(path),
            title=self._title_for(path, content),
            content=content,
            links=links,
            linked_notes=linked_notes,
        )

    def _candidate_path(self, reference: str) -> Path:
        raw_path = Path(reference)
        if raw_path.suffix != ".md":
            raw_path = raw_path.with_suffix(".md")

        candidate = raw_path if raw_path.is_absolute() else self.root / raw_path
        return self._safe_path(candidate)

    def _safe_path(self, path: Path) -> Path:
        resolved = path.expanduser().resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as error:
            msg = f"Vault path '{path}' escapes root '{self.root}'"
            raise VaultPathError(msg) from error
        return resolved

    def _relative_path(self, path: Path) -> str:
        return path.resolve().relative_to(self.root).as_posix()

    def _build_link_index(self) -> dict[str, Path]:
        index: dict[str, Path] = {}
        for path in self.iter_note_paths():
            relative = path.relative_to(self.root).with_suffix("").as_posix()
            content = path.read_text(encoding="utf-8")
            title = self._title_for(path, content)
            keys = {
                path.stem,
                relative,
                title,
                path.relative_to(self.root).as_posix(),
            }
            for key in keys:
                normalized = self._normalize_link(key)
                if normalized:
                    index.setdefault(normalized, path)
                    index.setdefault(normalized.lower(), path)
        return index

    @staticmethod
    def _normalize_link(link: str) -> str:
        return link.split("#", maxsplit=1)[0].split("|", maxsplit=1)[0].strip()

    @staticmethod
    def _title_for(path: Path, content: str) -> str:
        for line in content.splitlines():
            if line.startswith("# "):
                return line[2:].strip()
        return path.stem.replace("-", " ").strip()
