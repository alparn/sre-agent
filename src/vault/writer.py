"""Write and update Obsidian-compatible Markdown vault notes."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from git import Actor, InvalidGitRepositoryError, NoSuchPathError, Repo

from src.vault.reader import VaultPathError

NoteType = Literal["service", "incident", "pattern", "runbook"]

TEMPLATE_PATHS: dict[NoteType, str] = {
    "service": "services/{slug}.md",
    "incident": "incidents/{slug}.md",
    "pattern": "patterns/{slug}.md",
    "runbook": "runbooks/{slug}.md",
}

DEFAULT_LAYOUT = (
    "services",
    "infrastructure",
    "incidents",
    "patterns",
    "runbooks",
    "agent-notes/daily",
)

SLUG_PATTERN = re.compile(r"[^a-z0-9]+")
PLACEHOLDER_PATTERN = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class VaultWriteError(Exception):
    """Base error for vault write failures."""


class VaultTemplateError(VaultWriteError):
    """Raised when a requested note template is unavailable."""


class VaultWriter:
    """Template-aware writer for vault notes with optional Git audit commits."""

    def __init__(
        self,
        root: str | Path,
        *,
        git_auto_commit: bool = False,
        templates_dir: str | Path | None = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.git_auto_commit = git_auto_commit
        self.templates_dir = (
            Path(templates_dir).expanduser().resolve()
            if templates_dir is not None
            else Path(__file__).with_name("templates")
        )

    def ensure_layout(self) -> None:
        """Create the default Obsidian vault directory layout."""

        self.root.mkdir(parents=True, exist_ok=True)
        for directory in DEFAULT_LAYOUT:
            (self.root / directory).mkdir(parents=True, exist_ok=True)

        index_path = self.root / "_index.md"
        if not index_path.exists():
            index_path.write_text(
                "# SRE Agent Vault\n\n"
                "## Services\n"
                "- [[services]]\n\n"
                "## Infrastructure\n"
                "- [[infrastructure/topology]]\n"
                "- [[infrastructure/baselines]]\n\n"
                "## Incidents\n"
                "- [[incidents]]\n\n"
                "## Patterns\n"
                "- [[patterns]]\n\n"
                "## Runbooks\n"
                "- [[runbooks]]\n",
                encoding="utf-8",
            )

    def write_note(
        self,
        relative_path: str | Path,
        content: str,
        *,
        overwrite: bool = True,
        commit_message: str | None = None,
    ) -> Path:
        """Write a note at a safe path inside the vault."""

        self.ensure_layout()
        path = self._safe_note_path(relative_path)
        if path.exists() and not overwrite:
            msg = f"Vault note '{path.relative_to(self.root).as_posix()}' already exists"
            raise FileExistsError(msg)

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self._commit_if_enabled([path], commit_message or f"Update vault note {path.name}")
        return path

    def write_from_template(
        self,
        note_type: NoteType,
        name: str,
        values: dict[str, Any] | None = None,
        *,
        overwrite: bool = True,
        commit_message: str | None = None,
    ) -> Path:
        """Render a built-in template and write it to the note-type directory."""

        values = dict(values or {})
        slug = slugify(values.pop("slug", name))
        now = datetime.now(UTC)
        render_values: dict[str, Any] = {
            "date": now.date().isoformat(),
            "iso_timestamp": now.isoformat(),
            "name": name,
            "slug": slug,
            **values,
        }
        content = self.render_template(note_type, render_values)
        relative_path = TEMPLATE_PATHS[note_type].format(slug=slug)
        return self.write_note(
            relative_path,
            content,
            overwrite=overwrite,
            commit_message=commit_message or f"Write {note_type} vault note {slug}",
        )

    def append_to_section(
        self,
        relative_path: str | Path,
        section_heading: str,
        addition: str,
        *,
        commit_message: str | None = None,
    ) -> Path:
        """Append Markdown content to a heading, creating the heading when absent."""

        path = self._safe_note_path(relative_path)
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        heading = section_heading if section_heading.startswith("#") else f"## {section_heading}"
        addition_block = addition.rstrip() + "\n"

        if heading not in content:
            updated = content.rstrip() + f"\n\n{heading}\n{addition_block}"
        else:
            updated = content.rstrip() + f"\n{addition_block}"

        return self.write_note(
            relative_path,
            updated.lstrip(),
            overwrite=True,
            commit_message=commit_message or f"Append to vault note {path.name}",
        )

    def render_template(self, note_type: NoteType, values: dict[str, Any]) -> str:
        """Render a Markdown template, leaving unknown placeholders visible."""

        template_path = self.templates_dir / f"{note_type}.md"
        if not template_path.exists():
            msg = f"Vault template '{note_type}' does not exist at {template_path}"
            raise VaultTemplateError(msg)

        template = template_path.read_text(encoding="utf-8")
        formatted_values = {key: self._format_value(value) for key, value in values.items()}
        return PLACEHOLDER_PATTERN.sub(
            lambda match: formatted_values.get(match.group(1), match.group(0)),
            template,
        )

    def _safe_note_path(self, relative_path: str | Path) -> Path:
        raw_path = Path(relative_path)
        if raw_path.suffix != ".md":
            raw_path = raw_path.with_suffix(".md")

        candidate = raw_path if raw_path.is_absolute() else self.root / raw_path
        resolved = candidate.expanduser().resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as error:
            msg = f"Vault path '{relative_path}' escapes root '{self.root}'"
            raise VaultPathError(msg) from error
        return resolved

    def _commit_if_enabled(self, paths: list[Path], message: str) -> None:
        if not self.git_auto_commit:
            return

        try:
            repo = Repo(self.root, search_parent_directories=True)
        except (InvalidGitRepositoryError, NoSuchPathError):
            return

        repo_worktree = Path(repo.working_tree_dir or self.root).resolve()
        relative_paths = [path.resolve().relative_to(repo_worktree).as_posix() for path in paths]
        repo.index.add(relative_paths)
        if not repo.is_dirty(index=True, working_tree=True, untracked_files=True):
            return

        actor = Actor("sre-agent", "sre-agent@localhost")
        repo.index.commit(message, author=actor, committer=actor)

    @staticmethod
    def _format_value(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, list):
            if not value:
                return ""
            return "\n".join(f"- {item}" for item in value)
        if isinstance(value, dict):
            return "\n".join(f"- {key}: {item}" for key, item in value.items())
        return str(value)


def slugify(value: object) -> str:
    """Convert a note title to a stable lowercase filename slug."""

    slug = SLUG_PATTERN.sub("-", str(value).strip().lower()).strip("-")
    return slug or "untitled"
