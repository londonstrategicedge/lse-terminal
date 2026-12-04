"""Snapshots of confirmed agent writes in the terminal's text workspace."""
from pathlib import Path

MAX_SOURCE_BYTES = 64 * 1024


def workspace_source(path):
    """A bounded, lossless text read. None means absent or not a text artifact."""
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_SOURCE_BYTES + 1)
        if len(data) <= MAX_SOURCE_BYTES and b"\0" not in data:
            return data.decode("utf-8")
    except (OSError, UnicodeError):
        pass
    return None


class CliWorkspaceChanges:
    def __init__(self, root, supported_extensions, checkpoint, existing):
        self.root = root.resolve()
        self.extensions = supported_extensions
        self.checkpoint = checkpoint
        self.existing = existing
        self.previous = {}

    def relative_path(self, value):
        if not isinstance(value, str) or not value or len(value) > 4096:
            return None
        try:
            target = Path(value).expanduser()
            if not target.is_absolute():
                target = Path.home() / target
            if not target.is_relative_to(self.root) or target.resolve() != target:
                return None
            if target.suffix.lower() in self.extensions:
                return target.relative_to(self.root).as_posix()
        except (OSError, ValueError, RuntimeError):
            pass
        return None

    def native(self, names):
        """Read actual source only for paths the CLI identified as successful."""
        for name in dict.fromkeys(n for n in names if isinstance(n, str)):
            rel = self.relative_path(name)
            if not rel:
                continue
            after = workspace_source(self.root / rel)
            if after is None:
                continue
            if rel in self.previous:
                before = self.previous[rel]
            elif self.checkpoint is not None and (self.checkpoint / rel).exists():
                before = workspace_source(self.checkpoint / rel)
            else:
                before = "" if rel not in self.existing else None
            change = self.confirm(rel, before, after, new=rel not in self.existing and before == "")
            if change:
                yield change

    def confirm(self, rel, before, after, *, new=False):
        if before is None or after is None:
            return None
        already_seen = rel in self.previous
        if (already_seen and self.previous[rel] == after) or (before == after and not new):
            return None
        self.previous[rel] = after
        return {"type": "cli_workspace_change", "path": rel, "before": before, "source": after, "phase": "saved"}
