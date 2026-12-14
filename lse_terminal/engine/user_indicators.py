"""User-authored indicators: plain .py files in the config directory,
hot-loaded into the same registry as built-ins; and Pine Script files (the
user's and the bundled ones), which are kept and listed here and run in the
page.

The editing story of the terminal: a user writes the same one-file indicator
a contributor would PR, saves it in-app, and it appears in the picker
immediately. Files live in ``<config>/indicators/*.py`` so they survive
upgrades and are trivially shareable (send someone the file).
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import tempfile
import types
from pathlib import Path

from lse_terminal.contracts.indicator import REGISTRY
from lse_terminal.engine.config import config_dir
from lse_terminal.textfiles import read_text as _read_text

# Brue-language indicator scripts: no longer run (the Terminal's script
# language for the chart is Pine Script). A .brue file a user wrote is still
# listed, opened and deleted here, with BRUE_GONE as its error, so that nothing
# of theirs disappears; it is never executed and cannot be saved anew.
BRUE_EXTS = (".brue",)
# (No quotation mark in it: the editor puts these words into a tooltip.)
BRUE_GONE = ("Brue indicators are no longer run. Write it as a Pine Script "
             "indicator, a .pine file: + New indicator (Pine Script) in the editor.")

# Pine Script indicator scripts. The engine does not run them: a script runs in
# the page, in a worker beside the chart (ui/static/pine/), on the candles the
# chart holds. Here they are kept, listed and handed back, nothing more, so a
# Pine Script file is never in the REGISTRY and never reaches compute().
PINE_EXTS = (".pine",)

PINE_TEMPLATE = '''//@version=6
indicator("My Pine Script indicator", overlay = true)
length = input.int(20, "Length")
plot(ta.ema(close, length), "EMA", color = color.blue, linewidth = 2)
'''

# The indicators that come with the terminal, as Pine Script files.
BUNDLED_PINE_DIR = Path(__file__).resolve().parent.parent / "indicators" / "pine"

_PINE_DECLARATION = re.compile(r"^[ \t]*(indicator|strategy|study)[ \t]*\((.*)$", re.M)
_PINE_TITLE = re.compile(r"""^\s*(?:title\s*=\s*)?(["'])(.*?)\1""")


def pine_spec(stem: str, source: str) -> dict:
    """What the picker needs of a Pine Script file, read from its own
    declaration line: the name it is listed under and whether it draws over
    the price. Raises ValueError when the text has no declaration at all; any
    other fault of the script is the page's to find when it runs it."""
    m = _PINE_DECLARATION.search(source)
    if not m:
        raise ValueError('a Pine Script indicator declares itself: indicator("Name", overlay = true)')
    args = m.group(2)
    t = _PINE_TITLE.match(args)
    slug = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_") or "indicator"
    return {
        "name": "pine_" + slug,
        "title": (t.group(2).strip() if t and t.group(2).strip() else stem),
        "overlay": bool(re.search(r"\boverlay\s*=\s*true\b", args)),
        "source": source,
    }

TEMPLATE = '''"""My indicator. Edit the math, rename it, press Save.

The function receives the candle DataFrame (columns: ts, open, high, low,
close, volume) and must return a Series (one line) or DataFrame (multi-line).
overlay=True draws on the price chart; False gets its own pane.
"""

from lse_terminal import indicator


@indicator("my_indicator", title="My Indicator",
           params={"length": {"type": "int", "default": 20, "min": 1, "max": 500}})
def my_indicator(df, length=20):
    return df["close"].rolling(length).mean()
'''


def indicators_dir() -> Path:
    d = config_dir() / "indicators"
    d.mkdir(parents=True, exist_ok=True)
    return d


_BUNDLED: tuple[list[dict], dict[str, str]] | None = None


def _bundled() -> tuple[list[dict], dict[str, str]]:
    """(specs, {file: error}) of the bundled Pine Script indicators, read once."""
    global _BUNDLED
    if _BUNDLED is None:
        specs: list[dict] = []
        errors: dict[str, str] = {}
        if BUNDLED_PINE_DIR.is_dir():
            for path in sorted(BUNDLED_PINE_DIR.glob("*.pine")):
                try:
                    spec = pine_spec(path.stem, _read_text(path))
                except Exception as e:
                    errors[path.name] = f"{type(e).__name__}: {e}"
                    continue
                spec["bundled"] = True
                specs.append(spec)
        _BUNDLED = (specs, errors)
    return _BUNDLED


def bundled_pine_errors() -> dict[str, str]:
    """{file: error} for a bundled script that could not be read; a broken
    bundled script must never block startup."""
    return dict(_bundled()[1])


def _pine_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return _read_text(path)  # older desktop editors used the system encoding


class UserIndicators:
    """Loads user indicator files and tracks which registry names each file
    registered, so saves and deletes replace cleanly instead of accreting."""

    def __init__(self):
        self.file_names: dict[str, list[str]] = {}   # filename -> registry names
        self.file_errors: dict[str, str] = {}        # filename -> load error
        self.pine: dict[str, dict] = {}              # filename -> pine_spec() of a .pine file

    def load_all(self) -> None:
        for path in sorted(indicators_dir().glob("*.py")):
            self.load_file(path.name)
        # Brue-language indicators live in the SAME folder: one place for
        # a user's indicators regardless of language. Both extensions load
        # (BRUE_EXTS): a file under the previous extension is a Brue script.
        for path in sorted(p for ext in BRUE_EXTS
                           for p in indicators_dir().glob(f"*{ext}")):
            self.load_file(path.name)   # listed as no longer run (BRUE_GONE)
        for path in sorted(p for ext in PINE_EXTS
                           for p in indicators_dir().glob(f"*{ext}")):
            self.load_file(path.name)

    def load_file(self, filename: str) -> str | None:
        """(Re)load one file. Returns an error string or None on success."""
        path = indicators_dir() / filename
        # Drop whatever this file registered last time, then re-register.
        for name in self.file_names.pop(filename, []):
            REGISTRY.pop(name, None)
        self.file_errors.pop(filename, None)
        self.pine.pop(filename, None)

        if filename.endswith(PINE_EXTS):
            # Pine Script: kept and listed, never run here (PINE_EXTS above).
            try:
                spec = pine_spec(path.stem, _pine_text(path))
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                self.file_errors[filename] = err
                return err
            spec["file"] = filename
            self.pine[filename] = spec
            self.file_names[filename] = [spec["name"]]
            return None

        if filename.endswith(BRUE_EXTS):
            self.file_errors[filename] = BRUE_GONE
            return BRUE_GONE

        before = set(REGISTRY)
        mod_name = f"lse_terminal_user.{path.stem}"
        try:
            source = _read_text(path)
            module = types.ModuleType(mod_name)
            module.__file__ = str(path)
            sys.modules[mod_name] = module
            # exec the source directly instead of SourceFileLoader: the loader
            # trusts __pycache__ keyed on (mtime seconds, size), so a rapid
            # save with unchanged length re-runs STALE bytecode. Hot-reload
            # must always execute what is on disk right now.
            exec(compile(source, str(path), "exec"), module.__dict__)
        except Exception as e:
            # Roll back anything a half-executed file managed to register:
            # a broken user file must never leave ghosts in the picker.
            for name in set(REGISTRY) - before:
                REGISTRY.pop(name, None)
            err = f"{type(e).__name__}: {e}"
            self.file_errors[filename] = err
            return err

        self.file_names[filename] = sorted(set(REGISTRY) - before)
        return None

    def save(self, filename: str, source: str) -> str | None:
        if ("/" in filename or "\\" in filename or filename.startswith(".")):
            return "filename must be a plain name ending in .py or .pine"
        if filename.endswith(BRUE_EXTS):
            return BRUE_GONE
        if not filename.endswith((".py",) + PINE_EXTS):
            return "filename must be a plain name ending in .py or .pine"
        (indicators_dir() / filename).write_text(source, encoding="utf-8" if filename.endswith(PINE_EXTS) else None)
        return self.load_file(filename)

    def keep_chart_script(self, source: str) -> dict:
        """Publish a fully written .pine file once. A user's later edits keep their own file."""
        title = pine_spec("Chart indicator", source)["title"]
        slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:44] or "indicator"
        stem = f"chart_{slug}_{hashlib.sha256(source.encode()).hexdigest()[:12]}"
        folder = indicators_dir()
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
                out.write(source)
            for n in range(1, 1000):
                file = stem + ("" if n == 1 else f"_{n}") + ".pine"
                path = folder / file
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    if _pine_text(path) != source:
                        continue
                error = self.load_file(file)
                if error:
                    raise ValueError(error)
                return {"name": pine_spec(path.stem, source)["name"], "file": file, "title": title}
            raise ValueError("Too many saved revisions of this indicator.")
        finally:
            os.unlink(tmp)

    @staticmethod
    def _plain_name(filename: str) -> bool:
        # One path segment inside the indicators folder, nothing else: the
        # read and delete routes take the name from the URL and pathlib
        # treats a backslash as a separator on Windows, so the same rule
        # save() enforces applies before the folder is ever joined.
        return bool(filename) and "/" not in filename and "\\" not in filename \
            and not filename.startswith(".") and filename.endswith((".py",) + BRUE_EXTS + PINE_EXTS)

    def delete(self, filename: str) -> None:
        if not self._plain_name(filename):
            return
        for name in self.file_names.pop(filename, []):
            REGISTRY.pop(name, None)
        self.file_errors.pop(filename, None)
        self.pine.pop(filename, None)
        path = indicators_dir() / filename
        if path.exists():
            path.unlink()

    def read(self, filename: str) -> str | None:
        if not self._plain_name(filename):
            return None
        path = indicators_dir() / filename
        if not path.exists():
            return None
        return _pine_text(path) if filename.endswith(PINE_EXTS) else _read_text(path)

    def listing(self) -> list[dict]:
        files = sorted({p.name for p in indicators_dir().glob("*.py")}
                       | {p.name for ext in BRUE_EXTS + PINE_EXTS
                          for p in indicators_dir().glob(f"*{ext}")}
                       | set(self.file_errors))
        return [
            {"file": f, "names": self.file_names.get(f, []),
             "error": self.file_errors.get(f)}
            for f in files
        ]

    def pine_specs(self) -> list[dict]:
        """The user's Pine Script indicators as /api/indicators lists them:
        the same keys as an engine indicator, and `kind`, `source` and `file`,
        by which the page knows to run the script itself."""
        mine = {p["name"]: p for _f, p in sorted(self.pine.items())}
        # The terminal's own come first; a user's file of the same name takes
        # the bundled one's place, as a user's file always has.
        both = [p for p in _bundled()[0] if p["name"] not in mine] + list(mine.values())
        return [
            {"name": p["name"], "title": p["title"], "overlay": p["overlay"],
             "params": {}, "styles": {}, "kind": "pine", "source": p["source"],
             **({"file": p["file"]} if "file" in p else {"bundled": True})}
            for p in both
        ]

    def pine_names(self) -> set[str]:
        return {p["name"] for p in self.pine.values()} | {p["name"] for p in _bundled()[0]}
