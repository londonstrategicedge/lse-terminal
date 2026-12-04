"""Local chart studies written in a numeric subset of Python and pandas.

Model source is stored outside the executable user-plugin directory. The
interpreter reads syntax nodes and operates only on candle series and numbers.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import math
import operator
from pathlib import Path
import re

import numpy as np
import pandas as pd


COLUMNS = ("open", "high", "low", "close", "volume")
BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
REDUCTIONS = {"mean", "sum", "min", "max", "std", "median"}
STUDY_ID = re.compile(r"chart_py_[0-9a-f]{32}")


def _problem(node, message):
    return ValueError(f"Line {getattr(node, 'lineno', 1)}: {message}")


def _named(node, name):
    return isinstance(node, ast.Name) and node.id == name


def _docstring(node):
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _bind(call, names, defaults=()):
    """Bind literal syntax to a fixed public method signature without calling it."""
    if len(call.args) > len(names):
        raise _problem(call, "Too many arguments for this chart calculation.")
    values = dict(zip(names, call.args))
    for keyword in call.keywords:
        if keyword.arg not in names or keyword.arg in values:
            raise _problem(call, f"Use the supported arguments: {', '.join(names)}.")
        values[keyword.arg] = keyword.value
    for key, default in zip(reversed(names), reversed(defaults)):
        values.setdefault(key, default)
    if len(values) != len(names):
        raise _problem(call, f"Supply {', '.join(names)}.")
    return [values[name] for name in names]


class _SeriesMath:
    def __init__(self, frame):
        self.frame = frame.loc[:, list(COLUMNS)].astype(float)
        self.locals = {}

    def number(self, node):
        number = self.value(node) if isinstance(node, ast.AST) else node
        if type(number) not in (float, int) or not math.isfinite(number) or abs(number) > 1e15:
            raise _problem(node, "Use a finite numeric argument.")
        return number

    def window(self, node, minimum=1):
        length = self.number(node)
        if not minimum <= length <= 5000 or int(length) != length:
            raise _problem(node, f"Choose a whole number from {minimum} to 5000.")
        return int(length)

    def series(self, node):
        value = self.value(node)
        if not isinstance(value, pd.Series):
            raise _problem(node, "This calculation needs a candle series.")
        return value

    def value(self, node):
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            if abs(node.value) <= 1e15:
                return float(node.value)
        if isinstance(node, ast.Name) and node.id in self.locals:
            return self.locals[node.id]
        field = None
        if isinstance(node, ast.Attribute) and _named(node.value, "df"):
            field = node.attr
        if isinstance(node, ast.Subscript) and _named(node.value, "df") and isinstance(node.slice, ast.Constant):
            field = node.slice.value
        if type(field) is str and field in COLUMNS:
            return self.frame[field]
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            return BINARY[type(node.op)](self.value(node.left), self.value(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = self.value(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            return self.method(node)
        raise _problem(node, "Use OHLCV columns, named numeric calculations or a supported series method.")

    def method(self, call):
        method, target = call.func.attr, call.func.value
        if (isinstance(target, ast.Call) and isinstance(target.func, ast.Attribute)
                and target.func.attr in ("rolling", "ewm")):
            _bind(call, ())
            series = self.series(target.func.value)
            if target.func.attr == "rolling" and method in REDUCTIONS:
                length, periods = _bind(target, ("window", "min_periods"), (None,))
                length = self.window(length)
                periods = length if periods is None else self.window(periods, 0)
                if periods > length:
                    raise _problem(target, "min_periods must fit inside the rolling window.")
                return getattr(series.rolling(length, min_periods=periods), method)()
            if target.func.attr == "ewm" and method == "mean":
                if target.args:
                    raise _problem(target, "Use ewm(span=..., adjust=False) with a named span.")
                span, adjust = _bind(target, ("span", "adjust"), (True,))
                adjust = adjust.value if isinstance(adjust, ast.Constant) else adjust
                if type(adjust) is not bool:
                    raise _problem(target, "Use True or False for adjust.")
                return series.ewm(span=self.window(span), adjust=adjust).mean()
            raise _problem(call, "Use a rolling mean, sum, min, max, median or std, or an ewm mean.")
        series = self.series(target)
        if method in ("abs", "cumsum"):
            _bind(call, ())
            return getattr(series, method)()
        if method in ("shift", "diff", "pct_change"):
            periods, = _bind(call, ("periods",), (1,))
            periods = self.window(periods, 0)
            if method == "pct_change":
                return series.pct_change(periods=periods, fill_method=None)
            return getattr(series, method)(periods)
        if method == "fillna":
            value, = _bind(call, ("value",))
            return series.fillna(self.number(value))
        if method == "clip":
            bounds = _bind(call, ("lower", "upper"), (None, None))
            return series.clip(*(None if b is None or isinstance(b, ast.Constant) and b.value is None
                                 else self.number(b) for b in bounds))
        raise _problem(call, f"The chart does not support the series method {method!r}.")


@dataclass(frozen=True)
class Study:
    name: str
    title: str
    overlay: bool
    source: str
    body: tuple
    pandas_imported: bool

    def doc(self):
        return {"name": self.name, "title": self.title, "overlay": self.overlay, "params": {}, "styles": {},
                "kind": "chart-python", "language": "python", "source": self.source}

    def run(self, frame):
        maths = _SeriesMath(frame)
        try:
            for stmt in self.body[:-1]:
                maths.locals[stmt.targets[0].id] = maths.value(stmt.value)
            result = self.body[-1].value
            if (self.pandas_imported and isinstance(result, ast.Call) and isinstance(result.func, ast.Attribute)
                    and _named(result.func.value, "pd") and result.func.attr == "DataFrame"):
                data, = _bind(result, ("data",))
                if not isinstance(data, ast.Dict) or not 1 <= len(data.keys) <= 8:
                    raise _problem(result, "Return a DataFrame of one to eight named lines.")
                lines = {}
                for key, expr in zip(data.keys, data.values):
                    if not isinstance(key, ast.Constant) or not _label(key.value) or key.value in lines:
                        raise _problem(result, "Give each line a distinct text label.")
                    lines[key.value] = maths.series(expr)
                values = pd.DataFrame(lines)
            else:
                values = maths.series(result).to_frame(name=self.title)
            return values.replace([np.inf, -np.inf], np.nan)
        except ArithmeticError as exc:
            raise ValueError(f"Check the indicator arithmetic: {exc}") from exc


def _label(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 96 and value.isprintable()


@lru_cache(maxsize=128)
def _read(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError(f"Python syntax: {getattr(exc, 'msg', str(exc))}.") from exc
    if sum(1 for _ in ast.walk(tree)) > 384:
        raise ValueError("Keep a chart study within 384 syntax nodes.")
    imported = pandas_imported = False
    fn = None
    for stmt in tree.body:
        if _docstring(stmt):
            continue
        if fn is None and isinstance(stmt, ast.ImportFrom) and not stmt.level and stmt.module in (
                "lse_terminal", "lse_terminal.contracts", "lse_terminal.indicators"):
            if [(a.name, a.asname) for a in stmt.names] == [("indicator", None)]:
                imported = True
                continue
        if fn is None and isinstance(stmt, ast.Import) and [(a.name, a.asname) for a in stmt.names] == [("pandas", "pd")]:
            pandas_imported = True
            continue
        if fn is None and isinstance(stmt, ast.FunctionDef):
            fn = stmt
            continue
        raise _problem(stmt, "Use the indicator import, optional import pandas as pd, and one indicator function.")
    if not imported or fn is None or len(fn.decorator_list) != 1:
        raise ValueError("Import indicator from lse_terminal and declare one @indicator function.")
    args = fn.args
    if (len(args.args) != 1 or args.args[0].arg != "df" or args.posonlyargs or args.kwonlyargs or args.defaults
            or args.vararg or args.kwarg or args.args[0].annotation or fn.returns or getattr(fn, "type_params", None)):
        raise _problem(fn, "Declare a function with a single df argument.")
    decl = fn.decorator_list[0]
    if not isinstance(decl, ast.Call) or not _named(decl.func, "indicator") or len(decl.args) > 1:
        raise _problem(fn, 'Declare @indicator("study_name", title="Study title", overlay=True).')
    slug, title, overlay = _bind(decl, ("name", "title", "overlay"), (None, True))
    metadata = [item.value if isinstance(item, ast.Constant) else item for item in (slug, title, overlay)]
    slug, title, overlay = metadata
    if not _label(slug) or (title is not None and not _label(title)) or type(overlay) is not bool:
        raise _problem(decl, "Use a literal indicator name, optional title and boolean overlay.")
    body = tuple(stmt for stmt in fn.body if not _docstring(stmt))
    if not body or not isinstance(body[-1], ast.Return) or body[-1].value is None:
        raise _problem(fn, "End the indicator with a return of a series or a pd.DataFrame of series.")
    if len(body) > 48:
        raise _problem(fn, "Keep an indicator within 48 calculations.")
    for stmt in body[:-1]:
        if (not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name)
                or stmt.targets[0].id in ("df", "pd", "indicator") or stmt.targets[0].id.startswith("_")):
            raise _problem(stmt, "Use local numeric assignments followed by a return.")
    name = "chart_py_" + hashlib.sha256(source.encode("utf-8")).hexdigest()[:32]
    return Study(name, title or slug, overlay, source, body, pandas_imported)


def read_study(source):
    if not isinstance(source, str) or not 1 <= len(source) <= 32000:
        raise ValueError("Each Python chart study accepts up to 32,000 characters.")
    return _read(source.replace("\r\n", "\n").strip())


def verification_frame(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 5000:
        raise ValueError("Verify a Python study on one to 5000 chart candles.")
    for row in rows:
        if not isinstance(row, list) or len(row) != 6 or any(
                type(n) not in (int, float) or not (-1e30 <= n <= 1e30) for n in row[:5]):
            raise ValueError("Each candle needs a time and finite OHLC prices.")
        if row[5] is not None and (type(row[5]) not in (int, float) or not (-1e30 <= row[5] <= 1e30)):
            raise ValueError("Use a finite volume or null for an unavailable volume.")
    frame = pd.DataFrame(rows, columns=("ts", *COLUMNS), dtype=float)
    return frame


def chart_output(times, values, overlay, styles):
    series = {}
    for label in values.columns:
        series[label] = {
            "kind": styles.get(label, {}).get("kind", "line"),
            "points": [[int(t), float(v)] for t, v in zip(times, values[label]) if pd.notna(v) and math.isfinite(v)],
        }
    return {"overlay": overlay, "series": series}


class ChartPython:
    def __init__(self, folder: Path, write):
        self.folder = folder
        self.write = write

    def get(self, name):
        if not STUDY_ID.fullmatch(name):
            return None
        try:
            study = read_study((self.folder / (name + ".py")).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if study.name != name:
            raise ValueError("The saved Python study no longer matches its chart ID.")
        return study

    def specs(self):
        specs = []
        for path in self.folder.glob("chart_py_*.py"):
            try:
                study = self.get(path.stem)
                if study:
                    specs.append(study.doc())
            except (ValueError, OSError):
                continue
        return specs

    def keep(self, study):
        path = self.folder / (study.name + ".py")
        if not path.exists():
            self.write(path, study.source)
        return study.doc()

    def redraw(self, names, rows):
        if not isinstance(names, list) or not 1 <= len(names) <= 128:
            raise ValueError("Select one to 128 installed chart studies.")
        frame = verification_frame(rows)
        outputs = {}
        for name in names:
            study = self.get(name) if isinstance(name, str) else None
            if study is None:
                raise ValueError("The requested Python chart study is no longer installed.")
            outputs[name] = chart_output(frame.ts, study.run(frame), study.overlay, {})
        return {"indicators": outputs}

    def verify(self, scripts, rows, save=False, preview=False):
        if not isinstance(scripts, list) or not 1 <= len(scripts) <= 16 or any(type(flag) is not bool for flag in (save, preview)):
            raise ValueError("Use one to 16 Python chart studies and boolean save and preview options.")
        frame = verification_frame(rows)
        studies = [read_study(source) for source in scripts]
        reports = []
        indicators = {}
        for study in studies:
            values = study.run(frame)
            counts = {column: int(n) for column, n in values.count().items()}
            if not all(counts.values()):
                raise ValueError(f"{study.title}: a line returned no finite values on the selected candles. Check its window and inputs.")
            reports.append({**study.doc(), "points": counts})
            if preview:
                indicators[study.name] = chart_output(frame.ts, values, study.overlay, {})
        if save:
            for study in studies:
                self.keep(study)
        result = {"items": reports}
        if preview:
            result.update(candles=rows, indicators=indicators)
        return result
