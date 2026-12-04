"""`pd.read_csv("AAPL_1M")` reads the imported dataset of that name.

Python that the Terminal starts (the WORKSPACE console in Python mode, RUN,
the Algo Development terminals, the assistant's run_python and the ML jobs:
`cli.py --repl` and `--run-script`) runs in the workspace folder, but an
imported dataset is stored as `<config>/data/<slug>.csv`. A person who sees
`AAPL_1M.csv` in the explorer and writes `pd.read_csv("AAPL_1M.csv")` should
get that file, so `pandas.read_csv` is given one extra step here:

- a name that is NOT a file where the code runs (and not a URL), and that
  names exactly one library dataset, is read from the library;
- everything else (a real path, a URL, a buffer, a name matching nothing)
  reaches pandas unchanged, so a script that works today works the same.

A name matches, strongest first: the dataset's symbol (unique; what Copy code
writes); the name the explorer shows, with its extension; the symbol with
.csv or the stored file name; the shown name without its extension. Exact
spelling first, then ignoring case. A name several datasets share at the same
strength is refused with each one's symbol; a name that picks one dataset but
also names others is read, with a warning naming the others.

pandas is wrapped when it is first imported, by a one-shot import hook, so a
script that never imports pandas pays nothing and pandas is not loaded early.
"""

from __future__ import annotations

import functools
import os
import sys

_MARK = "_lse_dataset_names"


def _tiers(symbol: str, entry: dict) -> list[list[str]]:
    """The names one dataset answers to, strongest first."""
    file = str(entry.get("file") or "")
    shown = str(entry.get("name") or symbol)
    ext = str(entry.get("ext") or ".csv")
    return [
        [symbol],                           # its key, unique: what Copy code writes
        [shown + ext],                      # exactly what the explorer shows
        [symbol + ".csv"] + ([file, os.path.splitext(file)[0]] if file else []),
        [shown, shown + ".csv"],
    ]


def _label(symbol: str, entry: dict) -> str:
    folder = str(entry.get("folder") or "").strip("/")
    shown = str(entry.get("name") or symbol) + str(entry.get("ext") or ".csv")
    return f"{symbol} ({folder + '/' if folder else ''}{shown})"


def library_path(name) -> str | None:
    """The library file a dataset name means, else None.

    Raises FileNotFoundError when the name fits more than one dataset equally
    well (three imports all shown as "AAPL.csv"): reading one would be a
    guess, so the message names each by the symbol that reads it. When a
    name picks one dataset but other datasets answer to it too, it is read
    and a warning names the others.
    """
    if isinstance(name, os.PathLike):
        name = os.fspath(name)
    if not isinstance(name, str):
        return None
    text = name.strip()
    # No folder rule: a shown name may hold one ("Euro / US Dollar"), and
    # only names a dataset really carries can match.
    if not text or "://" in text:
        return None
    try:
        if os.path.exists(name):
            return None  # a real file where the code runs always wins
    except (OSError, ValueError):
        return None
    try:
        from lse_terminal.providers import userdata
        manifest = userdata.load_manifest()
        root = userdata.data_dir().resolve()
    except Exception:
        return None
    entries = [(s, e) for s, e in manifest.items() if isinstance(e, dict)]

    def matches(symbol, entry, tier, fold):
        names = _tiers(symbol, entry)[tier]
        if fold:
            return text.casefold() in [n.casefold() for n in names]
        return text in names

    chosen = None
    for fold in (False, True):
        for tier in range(4):
            hits = [s for s, e in entries if matches(s, e, tier, fold)]
            if len(hits) > 1:
                raise FileNotFoundError(
                    f"{name!r} is the name of {len(hits)} datasets in your library: "
                    + ", ".join(_label(s, manifest[s]) for s in sorted(hits))
                    + f'. Read one by its symbol, e.g. pd.read_csv("{sorted(hits)[0]}").')
            if hits:
                chosen = hits[0]
                break
        if chosen:
            break
    if chosen is None:
        return None
    others = sorted(s for s, e in entries if s != chosen and any(
        matches(s, e, tier, fold) for tier in range(4) for fold in (False, True)))
    if others:
        import warnings
        warnings.warn(
            f"{name!r} read {_label(chosen, manifest[chosen])}. It also names "
            + ", ".join(_label(s, manifest[s]) for s in others)
            + ": read those by their symbol.", stacklevel=3)
    file = manifest[chosen].get("file")
    if not file:
        return None
    path = (root / str(file)).resolve()
    if path.parent != root or not path.is_file():
        return None
    return str(path)


def wrap_read_csv(read_csv):
    """read_csv that also takes a library dataset's name; idempotent."""
    if getattr(read_csv, _MARK, False):
        return read_csv

    @functools.wraps(read_csv)
    def read_csv_by_name(*args, **kwargs):
        if args:
            path = library_path(args[0])
            if path is not None:
                args = (path,) + args[1:]
        elif "filepath_or_buffer" in kwargs:
            path = library_path(kwargs["filepath_or_buffer"])
            if path is not None:
                kwargs["filepath_or_buffer"] = path
        return read_csv(*args, **kwargs)

    setattr(read_csv_by_name, _MARK, True)
    return read_csv_by_name


def _patch(pandas_module) -> None:
    read_csv = getattr(pandas_module, "read_csv", None)
    if read_csv is not None:
        pandas_module.read_csv = wrap_read_csv(read_csv)


class _Loader:
    """pandas' own loader, with read_csv wrapped once pandas has loaded."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, attr):
        return getattr(self._inner, attr)

    def create_module(self, spec):
        create = getattr(self._inner, "create_module", None)
        return create(spec) if create is not None else None

    def exec_module(self, module):
        try:
            self._inner.exec_module(module)
        finally:
            # Leave pandas carrying its own loader, as if this were not here.
            module.__loader__ = self._inner
            if getattr(module, "__spec__", None) is not None:
                module.__spec__.loader = self._inner
        _patch(module)


class _AfterPandas:
    """Meta-path finder that answers only for `pandas`, once, and then
    leaves: it asks the other finders for pandas' spec and wraps its loader."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname != "pandas":
            return None
        try:
            sys.meta_path.remove(self)
        except ValueError:
            pass
        import importlib.util
        spec = importlib.util.find_spec("pandas")
        if spec is not None and spec.loader is not None:
            spec.loader = _Loader(spec.loader)
        return spec


def install() -> None:
    """Make pandas.read_csv take library dataset names in this process."""
    pandas_module = sys.modules.get("pandas")
    if pandas_module is not None and hasattr(pandas_module, "read_csv"):
        _patch(pandas_module)
        return
    if not any(isinstance(f, _AfterPandas) for f in sys.meta_path):
        sys.meta_path.insert(0, _AfterPandas())
