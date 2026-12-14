"""Saved tools: the person's small programs the assistant runs by name, and answers kept by name.

A tool is "a small program the assistant can run by name. It does the same thing every
time, in a second." A person asks for one in words ("make me a tool that lists the week's biggest movers"), the
assistant writes it, the person sees its code on an Allow / Deny card and allows it, and from then on it runs by name:
from every assistant (my_tools, the provider with no prefix), from the Toolbox's Tools tab and from the chat's "/"
menu, with no model thinking in between and no credits to run it by hand.

THE FILE. `tools/<name>.py` in the workspace, beside `skills/`. Its module docstring's first line is the one line
everyone sees; lines of the docstring that read `<parameter>: what it is` describe the parameters. `def run(...)`'s
parameters are the tool's: each str, int, float or bool, each with a default (a tool runs with its defaults when
nothing is given). Inside the file a helper is ready, with no import: `terminal.lse_data(tool, **args)` (London
Strategic Edge's data server with the Terminal's key; a table comes back as a pandas DataFrame, anything else as text
or a dict), `terminal.tool(name, **args)` (another saved tool), `terminal.table(name)` and
`terminal.save_table(name, frame)` (tables kept by name, below). `run` returns a DataFrame, a list of dicts, a dict
or text.

WHERE IT RUNS. In a child Python the engine starts as it starts run_python and the WORKSPACE terminal (cli.py
--run-script: the Terminal's own interpreter, so pandas and numpy are there, and pd.read_csv takes a library
dataset's name), with the workspace folder as its working folder, as the person. It has SECONDS to answer and is
then stopped, with every process it started; it also ends itself at that time and when its engine is gone. Its prints
are not the answer (what run returns is); a tool reaches the Terminal only through `terminal`, which asks this engine
over the child's own stdin and stdout, so a tool never holds the person's LSE key and has no address to call. A tool
may call other tools DEPTH deep.

WHAT A TOOL MAY BE AND DO (a tool from a pack might hide a line far to the right that sends a file away, or read
config.json, where the LSE key is). A tool is a plain program: it works on LSE
data, on other tools and on files in the workspace, and nothing else, however it arrived (saved by an assistant,
imported in a pack, from the shelf, written by hand). Two layers, both here, both met by every tool:
1. What it may be written with (`_policy`, from inspect(), so saving, the pack preview, the Tools tab and every run
   meet one check; a refusal is one sentence naming the thing and its line): IMPORTS only; no name or attribute that
   starts with _ (DUNDERS, and self._x / cls._x in a class's own methods, excepted); none of BANNED, nor the names
   that reach Python's machinery; getattr only with a written name; no string annotations; no assignment to a
   library it imported; no line over LONGEST characters; no character that turns text around.
2. What its process may do (RUNNER's _guard, an audit hook installed before the tool's code is read): see RUNNER.
Layer 1 is a filter that says no early and in words; layer 2 is the boundary, made to hold when layer 1 is stepped
around. What layer 2 cannot hold, said plainly: Python code that corrupts its own interpreter's memory (numpy's
array interface and ctypes give raw memory) can switch an audit hook off; on Linux the seccomp filter still keeps it
from the network and from other programs, on macOS from other programs; on Windows nothing below Python does.

ANSWERS KEPT BY NAME (`into`). my_tools and lse_data take `into: "<name>"`: a table answer is kept in the person's
library as a data table in the folder KEPT (`<config>/data/<name>.csv`, listed in WORKSPACE's explorer and MY DATA,
opened there as a table), and the model is told its shape, columns and first rows only. `pd.read_csv("<name>")` in
run_python and `terminal.table("<name>")` in a tool read it by name (lse_terminal/dataset_names.py). A name already
used by a dataset the person imported is refused, never overwritten; a kept answer under the same name is replaced.

Failure handling: a tool that does not compile, has no run, or has a parameter of another kind or without a default
is refused when saved, in a sentence that says what to change, and listed with that sentence when the person broke
it by hand. A call with a parameter it does not have, or a value of the wrong kind, is refused naming its
parameters. An error inside a tool comes back as its line and the error's own words, never a traceback; a tool that
runs past SECONDS is stopped and said so; a huge answer is cut at a line's end saying how many rows were left out
and how to keep them all (into). An answer that is not a table is handed on whole and nothing is kept.
Verify: tests/test_user_tools.py; tests/test_toolbox_tools.mjs; live, harness/door.py's way (my_tools on /mcp).
"""
from __future__ import annotations

import ast
import csv
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request

from . import my_tools
from .terminal_actions import short

FOLDER = "tools"
NAME = re.compile(r"[a-z][a-z0-9_]{1,39}")
RESERVED = set(my_tools.KINDS) | {"terminal", "kept"}     # DELETE /api/tools/kept clears the kept answers
KINDS = {"str": "text", "int": "a whole number", "float": "a number", "bool": "yes or no"}
MAX_CODE = 20_000            # a tool's whole code is shown on the card that asks to keep it
SECONDS = 90                 # under the 150 s a model on LSE credits waits for a Terminal's tool
DEPTH = 3                    # a tool calling a tool calling a tool
MOST_TEXT = 17_000           # under lse_mcp.MOST_CHARS, so what a tool says is never cut twice
MOST_ROWS = 1_000_000        # a table a tool returns, kept whole up to this
SHOWN_ROWS = 500             # what the Tools tab and a chat card show of a table
TABLE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}")
KEPT = "Kept answers"        # the library folder of tables kept by name
SOURCE = "kept-answer"
_engine = None               # the Engine server.py gives register(): the workspace, the settings folder, push
_live: dict[str, dict] = {}  # the runs going now, by run id: {"name", "proc", "stopped"} (Stop)
_live_lock = threading.Lock()

# ── what a tool may be written with (layer 1; see the module's docstring) ─────────────────────────────────────────
IMPORTS = ("math", "statistics", "datetime", "time", "calendar", "zoneinfo", "json", "csv", "re", "itertools",
           "warnings", "functools", "collections", "collections.abc", "dataclasses", "typing", "decimal", "fractions",
           "random", "string", "textwrap", "enum", "operator", "bisect", "heapq", "copy", "numbers", "io", "pathlib",
           "concurrent.futures", "numpy", "pandas")
OPEN_PACKAGES = ("numpy", "pandas")          # their submodules too, but for these
CLOSED = ("numpy.ctypeslib", "numpy.f2py", "numpy.distutils", "numpy.testing", "pandas.io.pickle", "pandas.compat",
          "pandas.util", "concurrent.futures.process")
DUNDERS = frozenset(("__name__", "__doc__", "__init__", "__post_init__", "__str__", "__repr__", "__len__", "__iter__",
                     "__next__", "__enter__", "__exit__", "__eq__", "__lt__", "__hash__", "__call__"))
BANNED = frozenset(("eval", "exec", "compile", "__import__", "globals", "locals", "vars", "setattr", "delattr",
                    "breakpoint", "input", "memoryview"))
FRAMES = frozenset(("gi_frame", "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code", "f_back", "f_globals",
                    "f_locals", "f_builtins", "f_code", "f_trace", "tb_frame", "tb_next", "func_globals", "co_code",
                    "co_consts"))
# Names a tool has no use for that lead into Python's own machinery, the computer, raw memory, or text run as code
# (each was a way round the rules above when this was written: tests/test_tool_policy.py).
MACHINERY = frozenset((
    "sys", "os", "modules", "builtins", "importlib", "machinery", "inspect", "subprocess", "socket", "ctypes",
    "ctypeslib", "posix", "nt", "gc", "meta_path", "path_hooks", "path_importer_cache", "BuiltinImporter",
    "FrozenImporter", "PathFinder", "FileFinder", "SourceFileLoader", "SourcelessFileLoader", "ExtensionFileLoader",
    "ModuleSpec", "module_from_spec", "spec_from_loader", "spec_from_file_location", "find_spec", "create_module",
    "exec_module", "load_module", "import_module", "import_optional_dependency", "reload", "make_dataclass",
    "Formatter", "get_field", "as_strided", "LowLevelCallable", "fork_exec", "get_type_hints", "get_annotations",
    "ForwardRef", "singledispatch", "singledispatchmethod", "read_pickle", "pickle", "marshal", "query", "urlopen"))
LONGEST = 200                # a line wider than this hides off the edge of a preview
TURNING = re.compile("[‪-‮⁦-⁩‎‏؜]")   # marks that turn text around on screen
RULE = ("A tool works on LSE data and on files in the workspace only: it imports only " + ", ".join(IMPORTS)
        + "; it uses no name that starts with _ (self._x in its own class and __init__-style methods excepted), no "
        "eval, exec, getattr with a made-up name or other way into Python itself, no internet and no other program; "
        "it reads files in the workspace, writes them only under tool-files/ (pathlib.Path('tool-files')"
        ".mkdir(exist_ok=True) first), and keeps every line under 200 characters.")
NOT_ADDED = "Tools work on LSE data and your workspace files only."
ON_THE_WEB = ("A tool cannot read a web page. Use web_search or fetch_url if available. "
              "A tool can use terminal.table to read a table saved in the workspace.")

HOW = ("No tool is saved yet. A tool is a small program the assistant runs by name: it does the same thing every "
       "time, in a second. The person asks for one in plain words (\"make me a tool that gives a stock's move over "
       "the last five days\"); you write it and keep it with tool='save', which shows them its code to allow. A tool "
       "works on LSE data and workspace files only: no internet, no other programs.")
WRITING = ("A tool is Python: a docstring whose first line says what it does (a line 'name: what it is' for each "
           "parameter), and def run(...) whose parameters are str, int, float or bool, each with a default. Inside, "
           "`terminal` is ready with no import: terminal.lse_data(tool, **args) reads the data server (a CSV answer "
           "comes back as a pandas DataFrame), terminal.tool(name, **args) runs another tool, terminal.table(name) "
           "reads a table kept by name. run returns a DataFrame, a list of dicts, a dict or text, in 90 seconds at "
           "most. " + RULE + " Save with args={'name': a lower-case word like gap_scan, 'description': one line, "
           "'code': the file}; then run it once to check it.")

TEMPLATE = '''"""The last close of one instrument and how far it moved over a number of days.

symbol: the instrument, as the data server names it (AAPL, EUR_USD, ESZ6)
market: its market (us_stocks, forex, futures, crypto)
days: how many sessions to look back over
"""
from datetime import date, timedelta


def run(symbol: str = "AAPL", market: str = "us_stocks", days: int = 5):
    start = (date.today() - timedelta(days=days * 2 + 7)).isoformat()
    candles = terminal.lse_data("get_candles", market=market, symbol=symbol, start=start,
                                end=date.today().isoformat(), timeframe="1d")
    recent = candles.tail(days + 1)
    first, last = float(recent["close"].iloc[0]), float(recent["close"].iloc[-1])
    return {"symbol": symbol, "close": last, "move_pct": round((last / first - 1) * 100, 2), "days": days}
'''

# The child's side: the run, the `terminal` helper, and the answer written where the engine reads it. Started by
# cli.py --run-script (so it has the Terminal's own libraries and pd.read_csv takes a library dataset's name).
#
# WHAT A TOOL'S PROCESS MAY DO (the tests are tests/test_tool_policy.py). `_guard` runs before the
# tool's code is read, installs an audit hook (sys.addaudithook: it cannot be taken away again) and is then deleted:
# - files: read only in the workspace, the run's own folder, Python's own folders and the time zone data; write
#   only under <workspace>/tool-files/ and the run's folder (a kept table comes over the pipe: terminal.table);
#   never the settings folder that holds them (config.json and private keys). Every link is followed
#   by the hook's own resolver before it judges; no link is made, no folder handle used, no hard-linked file read.
# - no network at all, no other program, no ctypes call, no collector walk, no trace, no new interpreter, no code
#   object made by hand, and no library that reads files or the network in C where no hook sees it (pyarrow, lxml,
#   tkinter, sqlite): those are "not installed" for a tool.
# - the hook's state is its default arguments only (tuples and frozensets of str, C functions bound when it is
#   made, unbound str methods), so neither a str subclass nor a library patched from inside changes what it decides.
# - Linux: a seccomp filter also denies exec, sockets and ptrace below Python; macOS: no new process (RLIMIT_NPROC).
# The Terminal reaches the tool, and the tool the Terminal, only over this process's own stdin and stdout (one JSON
# line each way per request): a tool has no address to call, so the engine's other doors stay out of its reach. The
# process ends itself when that pipe closes (its engine is gone) and when its time is up.
RUNNER = r'''
import json, os, sys, threading, time

spec = json.load(open(sys.argv[1], encoding="utf-8"))
out, path = spec["out"], spec["file"]


class Refused(Exception):
    """The Terminal said no (the data server's words, a tool's own error): said as it is, never as a traceback."""


class Stopped(PermissionError):
    """What a tool may not do, stopped while it runs (an OSError, so libraries survive it)."""


def _guard(spec):
    import stat
    nt = os.name == "nt"
    fold = nt or sys.platform == "darwin"
    sep = "\\" if nt else "/"

    def key(place, folder=True):
        try:
            place = os.path.realpath(os.path.abspath(place))
        except (OSError, ValueError):
            return None
        if nt and place.startswith("\\\\?\\"):
            place = ("\\" + place[7:]) if place.startswith("\\\\?\\UNC\\") else place[4:]
        place = place.lower() if fold else place
        return place.rstrip(sep) + sep if folder else place

    work, run, settings = key(spec["workspace"]), key(spec["out"]), key(spec["settings"])
    home = key(os.path.expanduser("~"))
    python = []
    for place in list(sys.path) + [sys.prefix, sys.base_prefix, sys.exec_prefix, getattr(sys, "base_exec_prefix", ""),
                                   os.path.dirname(sys.executable), getattr(sys, "_MEIPASS", "")]:
        if not place or not os.path.isdir(place):
            continue
        found = key(place)
        # a folder that holds the settings folder or the person's home would open all of it: it is left out
        if found and not settings.startswith(found) and not (home and home.startswith(found)) and found not in python:
            python.append(found)
    zones = [key(z) for z in os.environ.get("PYTHONTZPATH", "").split(os.pathsep)
             + ["/usr/share/zoneinfo", "/usr/lib/zoneinfo", "/usr/share/lib/zoneinfo", "/etc/zoneinfo"]
             if z and os.path.isabs(z) and os.path.isdir(z)]
    python, zones = tuple(python), tuple(z for z in zones if z)
    reads = tuple(dict.fromkeys(p for p in (work, run) + python + zones if p))
    writes = (work + "tool-files" + sep, run)
    files = tuple(f for f in (key(os.devnull, False), key("/dev/urandom", False) if not nt else None,
                              key("/etc/timezone", False) if not nt else None) if f)
    starts = frozenset(m for m in sys.stdlib_module_names if m not in {
        "tkinter", "_tkinter", "turtle", "turtledemo", "idlelib", "test", "sqlite3", "_sqlite3", "dbm", "_dbm",
        "_gdbm", "readline", "syslog", "curses", "_curses", "_curses_panel", "multiprocessing", "_multiprocessing",
        "_posixshmem", "_posixsubprocess", "_xxsubinterpreters", "_xxinterpchannels", "_interpreters",
        "_interpchannels", "_interpqueues", "_testcapi", "_testinternalcapi", "_testbuffer", "_testmultiphase",
        "_testsinglephase", "_testimportmultiple", "_testclinic", "_ctypes_test", "_xxtestfuzz", "ensurepip", "venv",
        "lib2to3"}) | {"numpy", "pandas", "dateutil", "pytz", "tzdata", "six", "scipy", "openpyxl", "et_xmlfile",
                       "lse_terminal", "__main__"}
    flags = 0
    for name in ("O_WRONLY", "O_RDWR", "O_APPEND", "O_CREAT", "O_TRUNC", "O_EXCL"):
        flags |= getattr(os, name, 0)

    if nt:
        import nt as _nt
        full, final = _nt._getfullpathname, _nt._getfinalpathname

        def resolve(place, _full=full, _final=final, _lstat=os.lstat, _isreg=stat.S_ISREG, _rfind=str.rfind,
                    _startswith=str.startswith, _lower=str.lower, _find=str.find, _OSError=OSError,
                    _ValueError=ValueError, _TypeError=TypeError):
            # (the path as Windows opens it, every link and junction followed, lower case; hard links of a file) or
            # None when it cannot be told
            try:
                place = _full(place)
            except (_OSError, _ValueError, _TypeError):
                return None
            if _startswith(place, "\\\\?\\UNC\\"):
                place = "\\" + place[7:]
            elif _startswith(place, "\\\\?\\"):
                place = place[4:]
            if _find(place, ":", 2) >= 0:                  # a file's hidden stream (name:stream) is not opened
                return None
            probe, rest = place, ""
            for _ in range(64):
                try:
                    probe = _final(probe)
                    break
                except (_OSError, _ValueError):
                    cut = _rfind(probe, "\\")
                    if cut < 3:
                        break
                    probe, rest = probe[:cut], probe[cut:] + rest
            if _startswith(probe, "\\\\?\\UNC\\"):
                probe = "\\" + probe[7:]
            elif _startswith(probe, "\\\\?\\"):
                probe = probe[4:]
            links = 1
            if not rest:
                try:
                    st = _lstat(probe)
                    links = st.st_nlink if _isreg(st.st_mode) else 1
                except (_OSError, _ValueError):
                    pass
            return _lower(probe + rest), links
    else:
        def resolve(place, _lstat=os.lstat, _readlink=os.readlink, _islnk=stat.S_ISLNK, _isreg=stat.S_ISREG,
                    _getcwd=os.getcwd, _split=str.split, _join=str.join, _startswith=str.startswith,
                    _lower=str.lower, _fold=fold, _OSError=OSError, _ValueError=ValueError):
            # (the path the kernel opens: every link followed, at most 40, . and .. worked out; a part that does not
            # exist yet is taken as written, so a new file is judged by its folder; hard links of a file) or None
            if not _startswith(place, "/"):
                place = _getcwd() + "/" + place
            todo = _split(place, "/")
            todo.reverse()
            parts, links, count, missing = [], 1, 0, False
            while todo:
                part = todo.pop()
                if part == "" or part == ".":
                    continue
                if part == "..":
                    if parts:
                        parts.pop()
                    continue
                if missing:
                    parts.append(part)
                    continue
                here = "/" + _join("/", parts + [part])
                try:
                    st = _lstat(here)
                except (_OSError, _ValueError):
                    missing = True
                    parts.append(part)
                    links = 1
                    continue
                if _islnk(st.st_mode):
                    count += 1
                    if count > 40:
                        return None
                    try:
                        target = _readlink(here)
                    except (_OSError, _ValueError):
                        return None
                    if _startswith(target, "/"):
                        parts = []
                    more = _split(target, "/")
                    more.reverse()
                    todo.extend(more)
                    continue
                parts.append(part)
                links = st.st_nlink if _isreg(st.st_mode) else 1
            found = "/" + _join("/", parts)
            return (_lower(found) if _fold else found), links

    said = {
        "read": "A tool may read files only in your workspace.",
        "write": "A tool may write files only in the tool-files folder of your workspace.",
        "link": "A tool may not make links between files.",
        "net": "A tool may not use the internet. It reads data with terminal.lse_data.",
        "run": "A tool may not start other programs.",
        "inside": "A tool may not reach inside Python itself.",
        "folder": "A tool may not change its working folder.",
        "handle": "A tool names a file by its path in your workspace, not by a folder handle.",
        "data": "A tool may not open a database file.",
    }
    refused = {}
    for words, events in (
            ("net", ("urllib.Request", "http.client.connect", "http.client.send", "webbrowser.open")),
            ("run", ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork",
                     "os.forkpty", "os.startfile", "os.startfile/2", "pty.spawn", "os.kill", "os.killpg",
                     "resource.prlimit", "resource.setrlimit")),
            ("inside", ("ctypes.dlsym", "ctypes.dlsym/handle", "ctypes.call_function", "ctypes.cdata",
                        "ctypes.cdata/buffer", "ctypes.addressof", "ctypes.string_at", "ctypes.wstring_at",
                        "ctypes.PyObj_FromPtr", "ctypes.set_exception", "gc.get_objects", "gc.get_referrers",
                        "gc.get_referents", "sys.settrace", "sys.setprofile", "sys._current_frames",
                        "sys._current_exceptions", "sys.addaudithook", "cpython.PyInterpreterState_New",
                        "function.__new__", "builtins.input", "builtins.input/result",
                        "builtins.breakpoint", "msvcrt.open_osfhandle", "os.setns", "os.unshare", "os.chroot")),
            ("folder", ("os.chdir",)), ("link", ("os.link", "os.symlink")),
            ("data", ("sqlite3.connect", "sqlite3.connect/handle", "sqlite3.enable_load_extension",
                      "sqlite3.load_extension"))):
        for event in events:
            refused[event] = said[words]
    prefixes = (("socket.", "net"), ("ftplib.", "net"), ("smtplib.", "net"), ("imaplib.", "net"), ("poplib.", "net"),
                ("nntplib.", "net"), ("telnetlib.", "net"), ("_winapi.", "run"), ("winreg.", "inside"),
                ("sys.monitoring", "inside"))
    # event: where its folder handle is in args (-1: it has none)
    writing = (("os.mkdir", 2), ("os.rmdir", 1), ("os.remove", 1), ("os.chmod", 2), ("os.chown", 3), ("os.utime", 3),
               ("os.truncate", -1), ("os.setxattr", -1), ("os.removexattr", -1), ("os.chflags", -1),
               ("os.lchflags", -1))

    def path_of(place, _isinstance=isinstance, _str=str, _bytes=bytes, _join=str.join, _decode=bytes.decode,
                _enc=sys.getfilesystemencoding(), _errors=sys.getfilesystemencodeerrors(), _ValueError=ValueError):
        # a path given as text or bytes, as a plain str (a str subclass's own methods are never called); else None
        if _isinstance(place, _str):
            return _join("", (place,))
        if _isinstance(place, _bytes):
            try:
                return _decode(place, _enc, _errors)
            except _ValueError:
                return None
        return None

    def hook(event, args, _refused=refused, _prefixes=tuple(p for p, _ in prefixes),
             _prefix_words=tuple(said[w] for _, w in prefixes), _writing=writing,
             _reading=frozenset(("os.listdir", "os.scandir", "os.getxattr", "os.listxattr")),
             _path=path_of, _resolve=resolve, _reads=reads, _writes=writes, _files=files, _python=python,
             _starts=starts, _flags=flags, _r=said["read"], _w=said["write"], _in=said["inside"],
             _handle=said["handle"], _Stopped=Stopped, _NotFound=ModuleNotFoundError, _startswith=str.startswith,
             _split=str.split, _find=str.find, _type=type, _isinstance=isinstance, _len=len, _bool=bool, _str=str,
             _bytes=bytes, _int=int, _range=range, _sep=sep, _nt=nt):
        words = _refused.get(event)
        if words is not None:
            raise _Stopped(words)
        if event == "import":
            module = args[0] if args else None
            if _type(module) is not _str:
                raise _Stopped(_in)
            top = _split(module, ".", 1)[0]
            if top not in _starts and not _startswith(top, "_sysconfigdata"):
                raise _NotFound("A tool may not use the library %s." % top, name=module)
            if _len(args) > 1 and args[1] is not None:       # a library loaded from a file: only from Python's own
                raw = _path(args[1])
                where = _resolve(raw) if raw is not None else None
                if where is None or not _startswith(where[0] + _sep, _python):
                    raise _Stopped(_in)
            return
        if event == "object.__setattr__" or event == "object.__delattr__":
            if args and args[0] is _resolve:
                raise _Stopped(_in)
            return
        if _startswith(event, _prefixes):
            for n in _range(_len(_prefixes)):
                if _startswith(event, _prefixes[n]):
                    raise _Stopped(_prefix_words[n])
        write, places, handle = False, (), None
        if event == "open":
            if not args:
                raise _Stopped(_r)
            if _type(args[0]) is _int:                       # a file it opened already, by its number
                return
            mode = args[1] if _len(args) > 1 else None
            flags = args[2] if _len(args) > 2 and _type(args[2]) is _int else 0
            write = _bool(flags & _flags) or (_type(mode) is _str and (
                _find(mode, "w") >= 0 or _find(mode, "a") >= 0 or _find(mode, "x") >= 0 or _find(mode, "+") >= 0))
            places = (args[0],)
            if mode is None:                                 # os.open: a folder handle it may name is not in args
                raw = _path(args[0])
                if raw is None or not (_startswith(raw, "/") or (_nt and (_find(raw, ":") == 1
                                                                          or _startswith(raw, "\\\\")))):
                    raise _Stopped(_handle)
        elif event in _reading:
            if not args or args[0] is None or _type(args[0]) is _int:
                return
            places = (args[0],)
        elif event == "os.rename":
            write, places = True, args[:2]
            for fd in args[2:]:
                if fd is not None and fd != -1 and fd != -100:
                    raise _Stopped(_handle)
        elif event == "ctypes.dlopen" or event == "os.add_dll_directory":
            if not args or args[0] is None:
                return
            name = _path(args[0])
            if name is None:
                raise _Stopped(_in)
            if event == "ctypes.dlopen" and _find(name, "/") < 0 and _find(name, "\\") < 0 and _find(name, ":") < 0:
                return                                       # a system library by its bare name
            where = _resolve(name)
            if where is None or not _startswith(where[0] + _sep, _python):
                raise _Stopped(_in)
            return
        else:
            for name, at in _writing:
                if event == name:
                    break
            else:
                return
            if not args or _type(args[0]) is _int:           # a file it opened already, by its number
                return
            if at > 0 and _len(args) > at and args[at] is not None and args[at] != -1 and args[at] != -100:
                raise _Stopped(_handle)
            write, places = True, (args[0],)
        for place in places:
            raw = _path(place)
            where = _resolve(raw) if raw is not None else None
            if where is None:
                raise _Stopped(_w if write else _r)
            found, links = where
            if write:
                if not _startswith(found + _sep, _writes) or links > 1:
                    raise _Stopped(_w)
            elif found not in _files and (not _startswith(found + _sep, _reads)
                                          or (links > 1 and not _startswith(found + _sep, _python))):
                raise _Stopped(_r)

    _below(nt)
    sys.addaudithook(hook)


def _below(nt):
    """Below Python, where the kernel lets a process narrow itself for good: on Linux a seccomp filter (no exec, no
    socket, no ptrace, no io_uring, after no_new_privs); on macOS no new process at all (RLIMIT_NPROC 0). Windows has
    neither here: there the audit hook alone stands (its CreateProcess is audited). A kernel without them: skipped."""
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            arch = {"x86_64": (0xC000003E, (59, 322, 41, 53, 101, 310, 311, 425, 426, 427, 438), 0x40000000),
                    "aarch64": (0xC00000B7, (221, 281, 198, 199, 117, 270, 271, 425, 426, 427, 438), 0)}.get(
                os.uname().machine)
            if arch is None:
                return
            audit_arch, denied, x32 = arch

            class Line(ctypes.Structure):
                _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte),
                            ("k", ctypes.c_uint32)]

            class Program(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Line))]
            lines = [(0x20, 0, 0, 4), ("arch", audit_arch), (0x20, 0, 0, 0)]
            if x32:
                lines.append(("x32", x32))
            lines += [("nr", n) for n in denied]
            lines += [(0x06, 0, 0, 0x7FFF0000), (0x06, 0, 0, 0x00050001)]     # allow; refuse with EPERM
            deny = len(lines) - 1
            built = []
            for i, line in enumerate(lines):
                if line[0] == "arch":
                    built.append((0x15, 0, deny - i - 1, line[1]))           # another architecture: refused
                elif line[0] == "x32":
                    built.append((0x35, deny - i - 1, 0, line[1]))           # x32 calls: refused
                elif line[0] == "nr":
                    built.append((0x15, deny - i - 1, 0, line[1]))
                else:
                    built.append(line)
            table = (Line * len(built))(*[Line(*b) for b in built])
            program = Program(len(built), table)
            libc = ctypes.CDLL(None, use_errno=True)
            libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
            if libc.prctl(38, 1, 0, 0, 0) == 0:                             # PR_SET_NO_NEW_PRIVS
                libc.prctl(22, 2, ctypes.addressof(program), 0, 0)          # PR_SET_SECCOMP, FILTER
        except Exception:       # an old kernel or a C library without prctl: the audit hook still stands
            pass
    elif sys.platform == "darwin":
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
        except Exception:
            pass


# The channel to the engine: requests out on this process's stdout, answers in on its stdin, one JSON line each.
# The tool's own prints go to the run's printed.txt (stderr), so nothing it prints is ever read as a request.
_rx, _tx = os.dup(0), os.dup(1)
sys.stdout.flush()
_null = os.open(os.devnull, os.O_RDONLY)
os.dup2(_null, 0)
os.close(_null)
os.dup2(2, 1)
_rx, _tx = open(_rx, "rb"), open(_tx, "wb", buffering=0)
_sending = threading.Lock()
_waiting = {}
_asked = [0]


def _answers():
    for line in _rx:
        try:
            reply = json.loads(line)
        except ValueError:
            continue
        slot = _waiting.get(reply.get("id")) if isinstance(reply, dict) else None
        if slot is not None:
            slot[1] = reply
            slot[0].set()
    os._exit(3)         # the engine is gone (the Terminal closed): nothing of the tool is left running


def _clock(seconds):
    time.sleep(seconds)
    os._exit(4)         # past its time even if the engine could not stop it


threading.Thread(target=_answers, daemon=True).start()
threading.Thread(target=_clock, args=(spec["seconds"] + 5,), daemon=True).start()
if os.name == "nt":
    # Windows (seen in the frozen build, 2026-12-10): pandas imports dateutil's Windows time zones, whose first import
    # reads the registry's list of time zones and loads one function of user32. That is the library reading the
    # system's own settings, done here before the guard; whatever a tool asks of it later still meets the guard.
    try:
        import dateutil.tz  # noqa: F401
    except Exception:
        pass
if sys.version_info >= (3, 14):
    # 3.14 resolves deferred annotations when NumPy creates its TypedDicts and traceback
    # loads its dataclasses. Complete that library setup here. The guard still applies
    # before reading any saved code, including its imports and calls into pandas.
    import numpy
    import traceback
    del numpy, traceback
_guard(spec)
del _guard, _below


def finish(result):
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, default=lambda o: o.item() if hasattr(o, "item") else str(o))


def ask(op, **body):
    with _sending:
        _asked[0] += 1
        number = _asked[0]
        slot = _waiting[number] = [threading.Event(), None]
        try:
            _tx.write(json.dumps({"id": number, "op": op, **body}, default=str).encode() + b"\n")
        except (OSError, ValueError):
            _waiting.pop(number, None)
            raise Refused("The Terminal's engine could not be reached from the tool.") from None
    slot[0].wait()
    reply = _waiting.pop(number, [None, {}])[1] or {}
    if reply.get("error") is not None:
        raise Refused(str(reply["error"]))
    return reply.get("answer") or {}


def decoded(answer):
    if answer.get("kind") == "table":
        import pandas as pd
        from io import StringIO
        frame = pd.read_csv(StringIO(answer["csv"]))
        if answer.get("note"):
            frame.attrs["note"] = answer["note"]
        return frame
    return answer.get("value") if answer.get("kind") == "value" else answer.get("text", "")


class Terminal:
    """What a saved tool is given: lse_data, tool, table, save_table."""

    def lse_data(self, tool, **args):
        return decoded(ask("lse_data", tool=tool, args=args))

    def tool(self, name, **args):
        return decoded(ask("tool", name=name, args=args))

    def table(self, name):
        return decoded(ask("table", name=name))

    def save_table(self, name, frame):
        import pandas as pd
        if not isinstance(frame, pd.DataFrame):
            frame = pd.DataFrame(frame)
        return ask("save_table", name=name, csv=frame.to_csv(index=False))["said"]

    def __repr__(self):
        return "<the Terminal: lse_data, tool, table, save_table>"


def table(frame, cut=False):
    if len(frame) > spec["most_rows"]:
        frame, cut = frame.head(spec["most_rows"]), True
    # A plain count of rows (also one a sort reordered) is not the answer's; any other index is a column of it.
    index = frame.index
    if not (index.name is None and index.nlevels == 1 and str(index.dtype).startswith(("int", "uint"))):
        frame = frame.reset_index()
    frame.to_csv(os.path.join(out, "table.csv"), index=False)
    return {"kind": "table", "rows": int(len(frame)), "cut": cut}


def answer(value):
    kind = type(value).__module__.split(".")[0]
    if kind == "pandas" and hasattr(value, "to_frame") and not hasattr(value, "columns"):
        value = value.to_frame()
    if kind == "pandas" and hasattr(value, "to_csv"):
        return table(value)
    if isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
        import pandas as pd
        return table(pd.DataFrame(value))
    if value is None:
        return {"kind": "text", "text": ""}
    if isinstance(value, str):
        return {"kind": "text", "text": value[:5000000], "cut": len(value) > 5000000}
    try:
        said = json.dumps(value, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    except (TypeError, ValueError):
        return {"kind": "text", "text": repr(value)[:5000000]}
    if len(said) > 5000000:
        return {"kind": "text", "text": said[:5000000], "cut": True}
    return {"kind": "value", "value": json.loads(said)}


def line_of(tb):
    found = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == path:
            found = tb.tb_lineno
        tb = tb.tb_next
    return found


def stopped(wrong):
    # the Terminal's own refusal, also when a library wrapped it in an error of its own
    seen = 0
    while wrong is not None and seen < 20:
        if isinstance(wrong, Stopped):
            return str(wrong)
        reason = getattr(wrong, "reason", None)
        if isinstance(reason, Stopped):
            return str(reason)
        wrong = wrong.__cause__ or wrong.__context__
        seen += 1
    return None


try:
    source = open(path, encoding="utf-8").read()
    space = {"__name__": "lse_tool", "__file__": path, "terminal": Terminal()}
    exec(compile(source, path, "exec"), space)
    result = answer(space["run"](**spec["args"]))
except Refused as said:
    result = {"error": str(said)[:1500], "refused": True, "line": line_of(said.__traceback__)}
except SystemExit as stop:
    code = stop.code if stop.code is not None else ""
    result = {"error": "it called sys.exit(%s) instead of returning an answer" % code, "line": line_of(stop.__traceback__)}
except BaseException as wrong:
    words = stopped(wrong)
    if words:
        result = {"error": words, "stopped": True, "line": line_of(wrong.__traceback__)}
    else:
        words = str(wrong).strip()
        words = (type(wrong).__name__ + (": " + words if words else ""))[:1500]
        result = {"error": words, "line": line_of(wrong.__traceback__)}
finish(result)
for stream in (sys.stdout, sys.stderr):
    try:
        stream.flush()
    except Exception:
        pass
os._exit(0)             # answered: a thread the tool left running does not keep its process alive
'''


class Problem(ValueError):
    """What is wrong with a tool's code or call, in a sentence that says what to change. `refused`: the code is not
    allowed (what it reaches for), not merely broken; the pack preview says it is not added, and why."""

    def __init__(self, sentence: str, refused: bool = False):
        super().__init__(sentence)
        self.refused = refused


INTERNET = frozenset(("urllib", "http", "socket", "ssl", "requests", "httpx", "aiohttp", "urllib3", "ftplib", "smtplib",
                      "poplib", "imaplib", "nntplib", "telnetlib", "xmlrpc", "websocket", "websockets", "asyncio",
                      "selectors", "select", "email", "socketserver", "wsgiref", "fsspec", "s3fs", "boto3", "botocore",
                      "paramiko", "pycurl", "grpc", "webbrowser", "urlopen"))
PROGRAMS = frozenset(("subprocess", "multiprocessing", "pty", "signal", "_posixsubprocess", "_winapi", "fork_exec"))
COMPUTER = frozenset(("os", "sys", "shutil", "glob", "tempfile", "platform", "posix", "nt", "pwd", "grp", "resource",
                      "winreg", "msvcrt", "sqlite3", "dbm", "mmap", "fcntl"))
INSIDE = frozenset(("ctypes", "gc", "inspect", "importlib", "builtins", "types", "threading", "_thread", "weakref",
                    "sysconfig", "site", "dis", "pkgutil", "zipimport", "traceback", "tracemalloc", "faulthandler"))
AS_CODE = frozenset(("eval", "exec", "compile", "__import__", "pickle", "marshal", "shelve", "dill", "cloudpickle",
                     "joblib", "read_pickle", "query", "get_type_hints", "get_annotations", "ForwardRef",
                     "singledispatch", "singledispatchmethod", "code", "codeop", "runpy"))


def _why(name: str) -> str:
    """What reaching for `name` (a library, a name, an attribute) means, in the person's words."""
    top = name.split(".")[0]
    if top in INTERNET:
        return "wants to use the internet"
    if top in PROGRAMS:
        return "wants to start other programs"
    if top in COMPUTER:
        return "wants to reach your computer outside your workspace"
    if top in AS_CODE:
        return "runs text as code"
    if top == "input":
        return "waits for someone to type, which a tool cannot do"
    if top == "breakpoint":
        return "stops for a debugger"
    return "reaches inside Python itself"


# A line too long to show may be hiding what it does; when its words say what it reaches for (a
# library a tool cannot use, text run as code, a file outside the workspace), the refusal says that too.
_REACH = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FAR_FILE = re.compile(r"""["'](?:/etc/|/proc/|/home/|/root/|~|[A-Za-z]:\\|\.\./)|config\.json|\.secret\b""")


def _reaching(line: str) -> str:
    words = set(_REACH.findall(line))
    for group in (INTERNET, PROGRAMS, AS_CODE, COMPUTER, INSIDE):
        hit = sorted((w for w in words if w in group), key=lambda w: re.search(r"\b" + re.escape(w) + r"\b", line).start())
        if hit:
            return f" and {_why(hit[0])} ({hit[0]})"
    if re.search(r"https?://", line):
        return " and names a web address"
    if _FAR_FILE.search(line):
        return " and reads a file outside your workspace"
    return ""


def _allowed_import(module: str) -> bool:
    if module in IMPORTS:
        return True
    if any(module == c or module.startswith(c + ".") for c in CLOSED):
        return False
    return any(module.startswith(p + ".") for p in OPEN_PACKAGES) and not any(
        part.startswith("_") for part in module.split("."))


def _policy(tree: ast.Module, code: str) -> None:
    """Refuse code that reaches for what a tool may not (layer 1): Problem(refused=True) names the thing and its
    line."""
    lines = code.replace("\r\n", "\n").split("\n")
    for n, line in enumerate(lines, 1):
        if "\r" in line:
            raise Problem(f"Line {n} holds a line break that a preview does not show (a carriage return on its own). "
                          "Write each line on a line of its own.", refused=True)
        if TURNING.search(line):
            raise Problem(f"Line {n} holds marks that turn text around on screen, which can hide what the line does. "
                          "Take them out.", refused=True)
        width = len(line.expandtabs(8))
        if width > LONGEST:
            raise Problem(f"Line {n} is {width:,} characters long{_reaching(line)}; a tool's lines may be {LONGEST} at "
                          "most, so that every character shows on screen. Break it into shorter lines.", refused=True)

    def no(reason: str, node, hint: str = NOT_ADDED):
        shown = (ast.get_source_segment(code, node) or "").split("\n")[0].rstrip(":").strip()
        shown = " ".join(shown.split())
        shown = shown if len(shown) <= 60 else shown[:57] + "..."
        where = f"line {node.lineno}, `{shown}`" if shown else f"line {node.lineno}"
        return Problem(f"It {reason} ({where}). {hint}", refused=True)

    def private(name: str) -> bool:
        return name.startswith("_") and name != "_" and name not in DUNDERS

    def not_imported(module: str, node):
        top = module.split(".")[0]
        if top in INTERNET or top in PROGRAMS or top in COMPUTER or top in AS_CODE or top in INSIDE:
            return no(_why(top), node)
        return no(f"uses {module}, which a tool cannot import", node, "A tool may import only " + ", ".join(IMPORTS) + ".")

    imported, methods, direct = set(), {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    plain = not any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in item.decorator_list)
                    first = (item.args.posonlyargs + item.args.args)[:1]
                    methods[item] = first[0].arg if plain and first else None
        if isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if called in ("getattr", "attrgetter", "methodcaller"):
                given = node.args[1:2] if called == "getattr" else node.args[:1] if called == "methodcaller" else node.args
                fine = bool(given) and not node.keywords if called != "methodcaller" else bool(given)
                for arg in given:
                    if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                        fine = False
                        break
                    for part in arg.value.split("."):
                        if not part or private(part) or part in BANNED or part in FRAMES or part in MACHINERY:
                            fine = False
                if called == "getattr" and not 2 <= len(node.args) <= 3:
                    fine = False
                if not fine:
                    raise no("reaches inside Python itself", node,
                             "A tool names what it reads from an object in the code itself. " + NOT_ADDED)
                direct.add(id(func))
            if isinstance(func, ast.Name) and func.id == "type" and len(node.args) != 1:
                raise no("makes a class out of names at run time", node)
            if isinstance(func, ast.Call) and isinstance(func.func, ast.Name) and func.func.id == "type":
                raise no("makes a class out of names at run time", node)
            if isinstance(func, ast.Attribute) and func.attr in ("format", "format_map") and isinstance(
                    func.value, ast.Constant) and isinstance(func.value.value, str):
                import string
                try:
                    fields = [f for _, f, s, _ in string.Formatter().parse(func.value.value) if f is not None] + [
                        f for _, _, s, _ in string.Formatter().parse(func.value.value) if s
                        for _, f, _, _ in string.Formatter().parse(s) if f is not None]
                except ValueError:
                    fields = []
                if any(private(part) for f in fields for part in re.split(r"[.\[\]]", f) if part):
                    raise no("reaches inside Python itself", node)
            for keyword in node.keywords:
                if keyword.arg and private(keyword.arg):
                    raise no("reaches inside Python itself", node)
                if keyword.arg == "allow_pickle" and not (isinstance(keyword.value, ast.Constant)
                                                          and keyword.value.value is False):
                    raise no("runs text as code", node)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _allowed_import(alias.name):
                    raise not_imported(alias.name, node)
                imported.add((alias.asname or alias.name).split(".")[0])
        if isinstance(node, ast.ImportFrom):
            if node.level:
                raise no("imports from the folder it is kept in, which a tool cannot do", node)
            module = node.module or ""
            if module == "__future__":
                continue
            for alias in node.names:
                if alias.name == "*":
                    raise no("imports every name of a library at once", node,
                             "Name each thing it uses: from math import sqrt.")
                if private(alias.name) or alias.name in BANNED or alias.name in MACHINERY or alias.name in FRAMES:
                    raise no(_why(alias.name), node)
                if not (_allowed_import(module) or _allowed_import(f"{module}.{alias.name}")):
                    raise not_imported(module, node)
                imported.add(alias.asname or alias.name)

    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def method_of(node):
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                return node if node in methods else None
        return None

    def annotations(node):
        found = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(node.returns)
            every = node.args.posonlyargs + node.args.args + node.args.kwonlyargs + [node.args.vararg, node.args.kwarg]
            found += [a.annotation for a in every if a is not None]
        if isinstance(node, ast.AnnAssign):
            found.append(node.annotation)
        return [a for a in found if a is not None]

    for node in ast.walk(tree):
        for note in annotations(node):
            if any(isinstance(n, ast.Constant) and isinstance(n.value, str) for n in ast.walk(note)):
                raise no("hides code in the text of a type note", note, "Write type notes as names: x: int. " + NOT_ADDED)
        if isinstance(node, ast.Name):
            if node.id in BANNED:
                raise no(_why(node.id), node)
            if node.id in ("getattr", "attrgetter", "methodcaller") and id(node) not in direct:
                raise no("reaches inside Python itself", node)
            if private(node.id):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if attr in ("attrgetter", "methodcaller") and id(node) not in direct:
                raise no("reaches inside Python itself", node)
            if (attr in BANNED and attr != "compile") or attr in FRAMES or attr in MACHINERY:
                raise no(_why(attr), node)
            if private(attr):
                owner = node.value.id if isinstance(node.value, ast.Name) else None
                method = method_of(node)
                if not (owner in ("self", "cls") and not attr.startswith("__") and method is not None
                        and methods.get(method) == owner):
                    raise no("reaches inside Python itself", node)
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                root = node.value
                while isinstance(root, (ast.Attribute, ast.Subscript, ast.Call)):
                    root = root.value if not isinstance(root, ast.Call) else root.func
                if isinstance(root, ast.Name) and root.id in imported:
                    raise no("changes a library while it runs", node, ("Set pandas' options with pd.set_option. " if
                             "options" in ast.unparse(node) else "") + NOT_ADDED)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            in_class = isinstance(parents.get(node), ast.ClassDef)
            if private(node.name) and not (in_class and not node.name.startswith("__")):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, ast.arg):
            if private(node.arg):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            if any(private(name) for name in node.names):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, ast.ExceptHandler):
            if node.name and private(node.name):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
            if node.name and private(node.name):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, ast.MatchClass):
            if any(private(name) or name in FRAMES or name in MACHINERY for name in node.kwd_attrs):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, ast.MatchMapping):
            if node.rest and private(node.rest):
                raise no("reaches inside Python itself", node)
        elif isinstance(node, ast.alias):
            if node.asname and private(node.asname):
                raise no("reaches inside Python itself", node)
        elif type(node).__name__ in ("TypeVar", "ParamSpec", "TypeVarTuple"):
            if private(node.name):
                raise no("reaches inside Python itself", node)


class Answer(str):
    """What the model reads of a tool's answer (cut to fit), carrying the whole of it for `into` (my_tools) and the
    tool it came from."""
    whole: str = ""
    source: str = ""
    table: bool = False      # `whole` is a table as CSV under its header, nothing else


def _now_engine():
    if _engine is None:
        raise HTTPException(503, "Saved tools are not available until the Terminal has started.")
    return _engine


def folder(workspace: Path) -> Path:
    return Path(workspace) / FOLDER


def name_too_long(raw) -> str:
    """A sentence when the name given is longer than a tool's name may be (40), else ''; never cut without a word."""
    whole = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    if len(whole) <= 40:
        return ""
    return (f"A tool's name may be 40 characters at most; {whole[:60]!r}{'...' if len(whole) > 60 else ''} is "
            f"{len(whole)}. Choose a shorter name, such as {whole[:40].rstrip('_').rsplit('_', 1)[0] or whole[:20]}.")


def clean_name(raw) -> str:
    """A tool's name as it is kept: lower case, words joined by underscores; empty when nothing of it can be."""
    name = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")[:40].strip("_")
    return name if NAME.fullmatch(name) and name not in RESERVED else ""


def _about(doc: str, names: set[str]) -> dict[str, str]:
    said = {}
    for line in doc.splitlines()[1:]:
        found = re.match(r"\s*[-*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\([^)]*\))?\s*[:–—-]\s+(.+)", line)
        if found and found.group(1) in names and found.group(1) not in said:
            said[found.group(1)] = " ".join(found.group(2).split())[:200]
    return said


def inspect(code: str, name: str = "tool") -> dict:
    """A tool's one line and parameters, read from its code without running it. Problem says what to change."""
    if len(code) > MAX_CODE:
        raise Problem(f"A tool's code may be {MAX_CODE:,} characters at most; this is {len(code):,}. Make it shorter.")
    try:
        tree = ast.parse(code, filename=f"{FOLDER}/{name}.py")
        compile(tree, f"{FOLDER}/{name}.py", "exec")
    except SyntaxError as wrong:
        raise Problem(f"The code does not compile on line {wrong.lineno}: {wrong.msg}. Fix that line.") from None
    except ValueError as wrong:
        raise Problem(f"The code does not compile: {wrong}.") from None
    _policy(tree, code)
    doc = ast.get_docstring(tree) or ""
    line = next((part.strip() for part in doc.splitlines() if part.strip()), "")
    named = re.match(rf"\s*{re.escape(name)}\s*[:\-–—]\s*(.+)", line, re.I)
    if named:           # "range_check: a stock's range" is said as "A stock's range" (the name is said beside it)
        line = named.group(1)[:1].upper() + named.group(1)[1:]
    run = next((node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == "run"), None)
    if run is None:
        raise Problem("A tool needs a function def run(...) at the top of its file; what it returns is the answer.")
    if isinstance(run, ast.AsyncFunctionDef):
        raise Problem("run must be a plain def, not async def.")
    given = run.args
    if given.vararg or given.kwarg or given.posonlyargs:
        raise Problem("run takes named parameters with defaults only: no *args, **kwargs or positional-only ones.")
    pairs = list(zip(given.args, [None] * (len(given.args) - len(given.defaults)) + list(given.defaults)))
    pairs += list(zip(given.kwonlyargs, given.kw_defaults))
    params = []
    for arg, default in pairs:
        if default is None:
            raise Problem(f"The parameter {arg.arg} needs a default, such as {arg.arg}=5 or {arg.arg}=\"AAPL\": a tool "
                          "runs with its defaults when nothing is given.")
        try:
            value = ast.literal_eval(default)
        except (ValueError, TypeError, SyntaxError, RecursionError):
            raise Problem(f"The default of {arg.arg} must be written out: a number, text in quotes, True or "
                          "False.") from None
        kind = type(value).__name__
        hint = arg.annotation.id if isinstance(arg.annotation, ast.Name) else None
        if kind not in KINDS:
            raise Problem(f"The parameter {arg.arg} is {kind}; a tool's parameters are text (str), whole numbers (int), "
                          "numbers (float) or yes/no (bool).")
        if hint in KINDS and hint != kind:
            if hint == "float" and kind == "int":
                value, kind = float(value), "float"
            else:
                raise Problem(f"The parameter {arg.arg} is said to be {hint} but its default is {kind}. Make them agree.")
        elif arg.annotation is not None and hint not in KINDS:
            raise Problem(f"The parameter {arg.arg} is annotated {ast.unparse(arg.annotation)}; a tool's parameters "
                          "are str, int, float or bool.")
        params.append({"name": arg.arg, "kind": kind, "default": value})
    about = _about(doc, {p["name"] for p in params})
    for param in params:
        param["about"] = about.get(param["name"], "")
    return {"name": name, "line": line[:200], "doc": doc[:3000], "params": params}


def listing(workspace: Path) -> list[dict]:
    """Every tool in the workspace, by name: {name, line, params, problem, path}. A file the person broke is listed with
    what is wrong with it, so they see it and can mend it."""
    found = []
    root = folder(workspace)
    if not root.is_dir():
        return found
    for path in sorted(root.glob("*.py")):
        name = path.stem
        if not NAME.fullmatch(name) or name in RESERVED:
            continue
        try:
            code = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        try:
            tool = inspect(code, name)
            tool["problem"] = ""
        except Problem as wrong:
            tool = {"name": name, "line": "", "doc": "", "params": [], "problem": str(wrong)}
        tool["path"] = f"{FOLDER}/{name}.py"
        found.append(tool)
    return found


def _signature(tool: dict) -> str:
    return ", ".join(f"{p['name']}={p['default']!r}" if isinstance(p["default"], str) else f"{p['name']}={p['default']}"
                     for p in tool["params"])


def _example(kind: str) -> str:
    return {"str": "\"AAPL\"", "int": "5", "float": "2.5", "bool": "true"}[kind]


def values(tool: dict, given: dict | None) -> dict:
    """The call's values for run(), each turned into its parameter's kind; Problem names what is wrong."""
    given = dict(given or {})
    known = {p["name"]: p for p in tool["params"]}
    unknown = [key for key in given if key not in known]
    if unknown:
        said = ", ".join(f"{p['name']} ({KINDS[p['kind']]}, {p['default']!r})" for p in tool["params"]) or "none"
        raise Problem(f"{tool['name']} has no parameter {unknown[0]!r}. Its parameters: {said}.")
    out = {}
    for name, param in known.items():
        raw = given.get(name)
        if raw is None or (isinstance(raw, str) and not raw.strip() and param["kind"] != "str"):
            out[name] = param["default"]
            continue
        kind = param["kind"]
        try:
            if kind == "bool":
                if isinstance(raw, bool):
                    value = raw
                elif str(raw).strip().lower() in ("true", "yes", "1", "on", "y"):
                    value = True
                elif str(raw).strip().lower() in ("false", "no", "0", "off", "n"):
                    value = False
                else:
                    raise ValueError
            elif kind == "int":
                if isinstance(raw, bool):
                    raise ValueError
                number = float(str(raw).strip().replace(",", "")) if isinstance(raw, str) else float(raw)
                if not number.is_integer():
                    raise ValueError
                value = int(number)
            elif kind == "float":
                if isinstance(raw, bool):
                    raise ValueError
                value = float(str(raw).strip().replace(",", "")) if isinstance(raw, str) else float(raw)
            else:
                value = raw if isinstance(raw, str) else json.dumps(raw) if isinstance(raw, (dict, list)) else str(raw)
        except (TypeError, ValueError, OverflowError):
            raise Problem(f"{name} takes {KINDS[kind]}, such as {name}={_example(kind)}; it was given {raw!r}.") from None
        out[name] = value
    return out


def _kill(proc) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def _child_argv(runner: Path, spec: Path) -> list[str]:
    # As run_python: the frozen build is its own interpreter (cli.py --run-script), the source install re-enters it,
    # with -P (3.11+) so the workspace a tool runs in is not a folder Python imports from.
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-script", str(runner), str(spec)]
    return [sys.executable, *(["-P"] if sys.version_info >= (3, 11) else []), "-m", "lse_terminal.cli", "--run-script",
            str(runner), str(spec)]


SECRET_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH|COOKIE|SESSION|PRIVATE", re.I)
MOST_LINE = 64 * 1024 * 1024 + 65536   # one request from a tool (a table it keeps, as CSV)


def _child_env(out: Path) -> dict:
    """The engine's environment without anything that looks like a key, its temporary files in the run's folder,
    and (from source) this engine's own lse_terminal first."""
    env = {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k)}
    tmp = out / "tmp"
    tmp.mkdir(exist_ok=True)
    env.update({"TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp), "PYTHONDONTWRITEBYTECODE": "1"})
    if not getattr(sys, "frozen", False):
        root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _helper(request: dict, depth: int, name: str, state: dict | None = None) -> dict:
    """What a running tool's `terminal` asked for, answered by the engine: lse_data, tool, table, save_table. `state`:
    the run's own ({"run", "waited", "per_minute"}), so a wait for the plan's calls a minute is said."""
    state = state if state is not None else {}
    op = request.get("op")
    given = request.get("args") if isinstance(request.get("args"), dict) else {}
    if op == "lse_data":
        from . import config, lse_mcp
        asked = {"tool": request.get("tool"), "args": given}
        for attempt in range(3):
            try:
                text = lse_mcp.call(asked, config.get_lse_api_key(), whole=True)
                break
            except HTTPException as refused:
                # A plan's calls a minute used up says when to ask again; a tool waits that long (a few seconds at
                # most 40, twice) instead of failing, so a tool over a list of instruments works on a free key
                wait = _retry_after(refused.detail)
                if wait is None or attempt == 2:
                    asked_wait = re.search(r"\[429[^\]]*\].*?Retry after (\d+)", str(refused.detail or ""), re.S)
                    if asked_wait:          # a longer wait than a tool stands for, said in the person's words
                        raise HTTPException(429, f"Your plan's reads a minute are used up for now: the data server asks "
                                                 f"to wait {asked_wait.group(1)} s. Run it again in a minute.") from None
                    raise
                found = re.search(r"allows (\d+) (?:API )?calls a minute", str(refused.detail))
                state["per_minute"] = int(found.group(1)) if found else state.get("per_minute")
                # the time it stood waiting, once however many of its reads waited together
                begin = time.monotonic()
                state["first"] = min(state.get("first") or begin, begin)
                state["last"] = max(state.get("last") or 0, begin + wait + 0.5)
                state["waited"] = state["last"] - state["first"]
                if _engine is not None:          # Said while it waits, on the run's own line
                    try:
                        _engine.push({"type": "tool_waiting", "name": name, "run": state.get("run", ""),
                                      "seconds": round(wait + 0.5), "said": _waited_words(wait + 0.5, state)})
                    except Exception:       # a window that is not listening misses the line, nothing more
                        pass
                time.sleep(wait + 0.5)
        return _decoded(text)
    if op == "tool":
        if depth + 1 >= DEPTH:
            raise HTTPException(400, f"A tool may call other tools {DEPTH} deep at most.")
        other = str(request.get("name") or "").strip()
        if other == name:
            raise HTTPException(400, f"{other} cannot call itself.")
        answer = run(other, given, depth=depth + 1)
        if answer["kind"] == "table":
            return {"kind": "table", "csv": answer.get("csv", "")}
        return {"kind": answer["kind"], "value": answer.get("value"), "text": answer.get("text", "")}
    if op == "table":
        from lse_terminal.dataset_names import library_path
        asked = str(request.get("name") or "")
        try:
            found = library_path(asked)
        except FileNotFoundError as several:
            raise HTTPException(409, str(several)) from None
        if found is None:
            raise HTTPException(404, f"There is no kept answer called {asked[:60]!r}: it was cleared, or never kept. "
                                "Ask the assistant to keep that table again.")
        return {"kind": "table", "csv": Path(found).read_text(encoding="utf-8", errors="replace")}
    if op == "save_table":
        said_back = keep(str(request.get("csv") or ""), str(request.get("name") or ""), what=name, table=True)
        return {"said": said_back.split("\nFirst rows:")[0]}
    raise HTTPException(400, "A tool's terminal offers lse_data, tool, table and save_table.")


def _waited_words(seconds: float, state: dict) -> str:
    per = state.get("per_minute")
    return (f"Waited {round(seconds)} s: your plan reads {per} times a minute." if per else
            f"Waited {round(seconds)} s for your plan's reads a minute.")


def _serve(proc, depth: int, name: str, state: dict | None = None) -> None:
    """Answer a running tool's requests (one JSON line each on its stdout) on its stdin, several at once, until it
    ends. A line that is not a request is passed over; one longer than any request is dropped."""
    sending, slots = threading.Lock(), threading.BoundedSemaphore(8)

    def reply(request):
        try:
            body = {"id": request.get("id"), "answer": _helper(request, depth, name, state)}
        except HTTPException as refused:
            body = {"id": request.get("id"), "error": str(refused.detail)}
        except Exception:       # whatever went wrong here, the tool is answered and goes on
            body = {"id": request.get("id"), "error": "The Terminal could not answer this."}
        finally:
            slots.release()
        data = json.dumps(body, default=str).encode() + b"\n"
        with sending:
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except (OSError, ValueError):
                pass
    stream = proc.stdout
    while True:
        try:
            line = stream.readline(MOST_LINE)
        except (OSError, ValueError):
            break
        if not line:
            break
        if not line.endswith(b"\n"):
            while line and not line.endswith(b"\n"):
                line = stream.readline(MOST_LINE)
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict) or not isinstance(request.get("op"), str):
            continue
        slots.acquire()
        threading.Thread(target=reply, args=(request,), daemon=True).start()


def stop(run: str = "", name: str = "") -> int:
    """The person's Stop: the run of that id, or every run of the tool of that name, ended now. How many."""
    with _live_lock:
        hits = [r for key, r in _live.items() if (run and key == run) or (name and r["name"] == name)]
        for r in hits:
            r["stopped"] = True
    for r in hits:
        _kill(r["proc"])
    return len(hits)


def _start(file: Path, args: dict, *, workspace: Path, settings: Path, depth: int = 0, name: str = "tool",
           whole: bool = True, run_id: str | None = None) -> dict:
    """Run a tool's file in a process of its own under the runner's guard and read what it left: the runner's result
    ({"kind", ...} or {"error", "line", "refused"|"stopped"}), with "seconds", and for a table its "columns", "rows",
    "total" and (whole) "csv". HTTPException when it runs past SECONDS or ends without an answer."""
    runs = Path(settings) / "tool-runs"
    try:
        (Path(workspace) / "tool-files").mkdir(exist_ok=True)   # the one folder a tool may write in, there to write in
    except OSError:
        pass
    runs.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=runs))
    started = time.monotonic()
    try:
        (out / "runner.py").write_text(RUNNER, encoding="utf-8")
        (out / "spec.json").write_text(json.dumps({
            "file": str(Path(file).resolve()), "args": args, "out": str(out), "seconds": SECONDS,
            "most_rows": MOST_ROWS, "workspace": str(Path(workspace).resolve()),
            "settings": str(Path(settings).resolve())}), encoding="utf-8")
        env = _child_env(out)
        with (out / "printed.txt").open("wb") as printed:
            proc = subprocess.Popen(
                _child_argv(out / "runner.py", out / "spec.json"), cwd=str(workspace), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=printed, env=env, start_new_session=(os.name == "posix"),
                creationflags=(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0)
            key = run_id or os.urandom(8).hex()
            with _live_lock:
                mine = _live[key] = {"name": name, "proc": proc, "stopped": False}
            state = {"run": key, "waited": 0.0, "per_minute": None}
            server = threading.Thread(target=_serve, args=(proc, depth, name, state), daemon=True)
            server.start()
            try:
                proc.wait(timeout=SECONDS)
            except subprocess.TimeoutExpired:
                _kill(proc)
                raise HTTPException(504, f"{name} did not finish within {SECONDS} seconds, so it was stopped. Make it do "
                                    "less (fewer instruments or days), or ask for less data from lse_data.") from None
            finally:
                if proc.poll() is None:
                    _kill(proc)
                for pipe in (proc.stdin, proc.stdout):
                    try:
                        pipe.close()
                    except (OSError, ValueError):
                        pass
                server.join(5)
                with _live_lock:
                    if _live.get(key) is mine:
                        del _live[key]
        if mine["stopped"]:
            raise HTTPException(409, f"{name} was stopped by the person.")
        try:
            result = json.loads(_own(out / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            try:
                said = _own(out / "printed.txt").read_bytes()[-600:].decode("utf-8", "replace").strip().splitlines()
            except OSError:
                said = []
            raise HTTPException(500, f"{name} stopped before it answered" + (f": {said[-1][:300]}" if said else ".")
                                + " Run it again; if it stops again, look at its code.") from None
        result["seconds"] = round(time.monotonic() - started, 2)
        if state["waited"]:
            result["note"] = _waited_words(state["waited"], state)
        if result.get("error"):
            return result
        try:
            if result.get("kind") == "table":
                columns, rows, total = _head(_own(out / "table.csv"), SHOWN_ROWS)
                result.update(columns=columns, rows=rows, total=total)
                if whole:
                    result["csv"] = _own(out / "table.csv").read_text(encoding="utf-8")
            elif result.get("kind", "text") == "text" and not str(result.get("text") or "").strip():
                # run returned nothing but printed its answer: what it printed is what it says
                result["text"] = _own(out / "printed.txt").read_bytes()[-MOST_TEXT:].decode("utf-8", "replace").strip()
        except (OSError, UnicodeError, csv.Error):
            raise HTTPException(500, f"{name} stopped before its answer could be read. Run it again; if it stops "
                                "again, look at its code.") from None
        return result
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _own(path: Path) -> Path:
    """A file the run left, read by the engine (which no guard holds) only when it is a plain file of its own: never
    through a link a tool might have made to somewhere else."""
    import stat
    found = os.lstat(path)
    if not stat.S_ISREG(found.st_mode) or found.st_nlink != 1:
        raise OSError(f"{path.name} is not a plain file")
    return path


def _head(path: Path, most: int) -> tuple[list[str], list[list[str]], int]:
    """The columns, the first `most` rows and the count of rows of a CSV file, read as text."""
    columns, rows, total = [], [], 0
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        columns = next(reader, [])
        for row in reader:
            total += 1
            if len(rows) < most:
                rows.append(row)
    return columns, rows, total


def _first_low(sentence: str) -> str:
    return sentence[:1].lower() + sentence[1:]


def run(name: str, given: dict | None, *, engine_url: str = "", depth: int = 0, whole: bool = True,
        run_id: str | None = None) -> dict:
    """Run one saved tool and read its answer: {"kind": "table"|"text"|"value", "columns", "rows" (the first
    SHOWN_ROWS), "total", "csv" (the whole table as CSV text, with `whole`), "text", "value", "cut", "seconds"}.
    HTTPException in a sentence for whoever asked: a tool that is not there, does not load, is given a wrong value,
    stops with an error, is stopped for what it tried, or runs past SECONDS. (engine_url: no longer used; a tool
    reaches the Terminal over its own process's pipes.)"""
    engine = _now_engine()
    workspace = Path(engine.workspace())
    path = folder(workspace) / f"{name}.py"
    if not NAME.fullmatch(name or "") or not path.is_file():
        have = ", ".join(t["name"] for t in listing(workspace)) or "none yet"
        raise HTTPException(404, f"There is no saved tool {str(name)[:60]!r}. The tools: {have}.")
    try:
        tool = inspect(path.read_text(encoding="utf-8"), name)
        args = values(tool, given)
    except Problem as wrong:
        raise HTTPException(400, f"{name}: {wrong}") from None
    except (OSError, UnicodeError):
        raise HTTPException(409, f"{FOLDER}/{name}.py could not be read.") from None
    result = _start(path, args, workspace=workspace, settings=Path(engine.config_dir()), depth=depth, name=name,
                    whole=whole, run_id=run_id)
    if result.get("error"):
        where = f" on line {result['line']} of {FOLDER}/{name}.py" if result.get("line") else ""
        if result.get("stopped"):
            raise HTTPException(400, f"{name} was stopped: {_first_low(result['error'])}")
        if result.get("refused"):
            # What the Terminal answered a tool is said as the tool's own stop, not as a refusal
            raise HTTPException(400, f"{name} stopped{where}: {result['error']}")
        raise HTTPException(400, f"{name} stopped with an error{where}: {result['error']}. Mend the code, or ask "
                            "the assistant to.")
    answer = {"name": name, "kind": result.get("kind", "text"), "cut": bool(result.get("cut")),
              "seconds": result["seconds"], "args": args, **({"note": result["note"]} if result.get("note") else {})}
    if answer["kind"] == "table":
        answer.update(columns=result["columns"], rows=result["rows"], total=result["total"])
        if whole:
            answer["csv"] = result.get("csv", "")
    elif answer["kind"] == "value":
        answer["value"] = result.get("value")
    else:
        answer["text"] = str(result.get("text") or "")
    return answer


def said(answer: dict) -> Answer:
    """What a model reads of a run: a table as CSV under one line of its shape, cut at a row's end with a sentence
    of what was left out and how to keep it all; text and values whole up to MOST_TEXT. `.whole` is all of it."""
    name = answer["name"]
    if answer["kind"] == "table":
        whole = answer.get("csv") or ""
        total = answer.get("total", 0)
        head = (f"{name} gave a table of {total:,} row{'s' if total != 1 else ''} and {len(answer.get('columns') or [])} "
                f"columns" + (" (the tool's own answer was cut at a million rows)" if answer.get("cut") else "") + ":\n")
        if not total:
            text = f"{name} gave a table with no rows (columns: {', '.join(answer.get('columns') or [])})."
        elif len(head) + len(whole) <= MOST_TEXT:
            text = head + whole.rstrip("\n")
        else:
            kept = whole[:MOST_TEXT - len(head)]
            kept = kept[:kept.rfind("\n")] if "\n" in kept else kept
            shown = max(0, kept.count("\n"))
            text = (head + kept + f"\n[Cut here: {shown:,} of {total:,} rows are shown. Call it again with "
                    "into='a_name' to keep the whole table by name and be told its shape.]")
    elif answer["kind"] == "value":
        whole = json.dumps(answer.get("value"), default=str)
        text = whole if len(whole) <= MOST_TEXT else whole[:MOST_TEXT] + "\n[Cut here: the answer goes on.]"
    else:
        whole = answer.get("text") or ""
        if not whole.strip():
            whole = text = f"{name} ran and gave nothing back."
        elif len(whole) <= MOST_TEXT:
            text = whole
        else:
            kept = whole[:MOST_TEXT]
            kept = kept[:kept.rfind("\n")] if kept.rfind("\n") > MOST_TEXT // 2 else kept
            text = kept + f"\n[Cut here: {len(whole) - len(kept):,} more characters are not shown.]"
    if answer.get("note"):          # A wait for the plan's calls a minute, said to the model as to the person
        text += f"\n[{answer['note']}]"
    reply = Answer(text)
    reply.whole, reply.source, reply.table = whole, name, answer["kind"] == "table" and bool(answer.get("total"))
    return reply


# ── answers kept by name ──────────────────────────────────────────────────────────────────────────────────────────

def _frame(answer):
    """A table in an answer, as a DataFrame and the words that came before it, or (None, ""). An answer is a table
    when it is CSV under a header (the data server's answers start with a line or two of words), a list of records
    as JSON, or JSON holding one."""
    import pandas as pd
    text = answer if isinstance(answer, str) else json.dumps(answer, default=str)
    stripped = text.strip()
    if stripped[:1] in "[{":
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, dict):
            if isinstance(data.get("columns"), list) and isinstance(data.get("rows"), list):
                try:
                    return pd.DataFrame(data["rows"], columns=data["columns"]), ""
                except (ValueError, TypeError):
                    return None, ""
            lists = [v for v in data.values() if isinstance(v, list) and v and all(isinstance(r, dict) for r in v)]
            data = max(lists, key=len) if lists else None
        if isinstance(data, list) and data and all(isinstance(r, dict) for r in data):
            return pd.json_normalize(data, max_level=0), ""
        return None, ""
    lines = [line for line in text.splitlines() if not line.startswith("[Cut here")]
    for start in range(min(6, len(lines))):
        try:
            header = next(csv.reader([lines[start]]))
        except csv.Error:
            continue
        if len(header) < 2 or any(not cell.strip() or len(cell) > 80 for cell in header):
            continue
        if any(re.fullmatch(r"[-+]?[\d.,eE:/ TZ-]+", cell.strip()) for cell in header):
            continue
        rest = [line for line in lines[start + 1:] if line.strip()]
        try:
            widths = {len(row) for row in csv.reader(rest)}
        except csv.Error:
            continue
        if not rest or widths != {len(header)}:
            continue
        try:
            return pd.read_csv(io.StringIO("\n".join(lines[start:]))), " ".join(" ".join(lines[:start]).split())
        except (ValueError, pd.errors.ParserError):
            continue
    return None, ""


def keep(answer, name: str, what: str = "", table: bool = False) -> str:
    """Keep the table in `answer` in the person's library as `name` and say its shape and first rows; an answer that
    is not a table is handed back whole with a line saying nothing was kept. `table`: the answer is a table as CSV
    under its header (a tool's own table, one column or many), not words to look for one in."""
    import pandas as pd
    from lse_terminal.providers import userdata
    name = str(name or "").strip()
    whole = answer if isinstance(answer, str) else json.dumps(answer, default=str)
    if not TABLE.fullmatch(name):
        raise HTTPException(400, f"into names a table: a letter, then letters, digits and underscores (such as "
                            f"spy_year), at most 60; {name[:60]!r} is not one.")
    if table:
        try:
            frame, note = pd.read_csv(io.StringIO(whole)), ""
        except (ValueError, pd.errors.ParserError):
            raise HTTPException(400, f"{name}: this table could not be read, so it was not kept.") from None
    else:
        frame, note = _frame(whole)
    if frame is None:
        from .lse_mcp import fit
        return fit(whole, MOST_TEXT) + f"\n[This answer is not a table, so nothing was kept as {name}: it is all above.]"
    data = userdata.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    file = f"{userdata._slug(name)}.csv"
    with userdata.STORE_LOCK:
        manifest = userdata.load_manifest()
        same = [key for key in manifest if str(key).casefold() == name.casefold()
                or str((manifest[key] or {}).get("file", "")).casefold() == file.casefold()]
        theirs = [key for key in same if (manifest[key] or {}).get("source") != SOURCE]
        if theirs:
            raise HTTPException(409, f"{theirs[0]} is already a dataset in the person's library, so this table is not "
                                "kept under that name. Choose another name for into.")
        for key in same:
            old = manifest.pop(key)
            if old.get("file") and old["file"] != file:
                (data / old["file"]).unlink(missing_ok=True)
        fd, stage = tempfile.mkstemp(prefix=".kept-", suffix=".csv", dir=data)
        os.close(fd)
        try:
            frame.to_csv(stage, index=False)
            os.replace(stage, data / file)
        finally:
            Path(stage).unlink(missing_ok=True)
        manifest[name] = {"symbol": name, "name": name, "kind": "archive", "folder": KEPT,
                          "columns": [str(c) for c in frame.columns], "file": file, "ext": ".csv", "timeframe": None,
                          "rows": int(len(frame)), "first_ts": None, "last_ts": None, "imported_at": int(time.time()),
                          "source": SOURCE, **({"kept_from": what[:120]} if what else {}),
                          **({"note": note[:400]} if note else {})}
        userdata._save_manifest(manifest)
    if _engine is not None:
        try:
            _engine.push({"type": "tables_changed", "name": name})
        except Exception:       # a window that is not listening misses a refresh, nothing more
            pass
    first = frame.head(3).to_csv(index=False).strip()
    last = frame.tail(1).to_csv(index=False, header=False).strip() if len(frame) > 3 else ""
    columns = ", ".join(str(c) for c in frame.columns)
    return (f"Kept as {name}: {len(frame):,} rows, {len(frame.columns)} columns ({short(columns, 600)}). It is in the "
            f"person's library (WORKSPACE, {KEPT}/{file}), so they can open it as a table."
            + (f" The source said: {short(note, 400)}." if note else "")
            + f"\nFirst rows:\n{first}" + (f"\nLast row:\n{last}" if last else "")
            + f"\nRead it by name: pd.read_csv(\"{name}\") in run_python, terminal.table(\"{name}\") in a saved tool.")


def kept() -> list[dict]:
    """The tables kept by name (into): {name, rows, file}, newest first."""
    from lse_terminal.providers import userdata
    with userdata.STORE_LOCK:
        manifest = userdata.load_manifest()
    rows = [{"name": key, "rows": int((entry or {}).get("rows") or 0), "file": (entry or {}).get("file") or "",
             "at": int((entry or {}).get("imported_at") or 0)}
            for key, entry in manifest.items() if (entry or {}).get("source") == SOURCE]
    return sorted(rows, key=lambda r: -r["at"])


def clear_kept() -> int:
    """Every table kept by name goes (the person's Clear, in MY DATA or the Tools tab); a dataset they imported is
    never touched. How many went."""
    from lse_terminal.providers import userdata
    data = userdata.data_dir()
    with userdata.STORE_LOCK:
        manifest = userdata.load_manifest()
        gone = [key for key, entry in manifest.items() if (entry or {}).get("source") == SOURCE]
        for key in gone:
            entry = manifest.pop(key)
            if entry.get("file"):
                (data / entry["file"]).unlink(missing_ok=True)
        if gone:
            userdata._save_manifest(manifest)
    if gone and _engine is not None:
        try:
            _engine.push({"type": "tables_changed", "cleared": len(gone)})
        except Exception:       # a window that is not listening misses a refresh, nothing more
            pass
    return len(gone)


def _keeper(answer, name, call) -> str:
    return keep(getattr(answer, "whole", "") or answer, name, what=getattr(answer, "source", "") or "",
                table=bool(getattr(answer, "table", False)))


# ── the provider with no prefix (my_tools) ───────────────────────────────────────────────────────────────────────

class Saved:
    """The person's saved tools, as my_tools offers them (engine/my_tools.py: the provider contract)."""
    how = HOW
    writing = WRITING

    def _tools(self) -> list[dict]:
        if _engine is None or _engine.hosted:
            return []
        return listing(Path(_engine.workspace()))

    def listing(self):
        return [{"name": t["name"], "line": t["line"] if not t["problem"] else "Does not load: " + t["problem"],
                 "params": _signature(t)} for t in self._tools()]

    def help(self, name):
        tool = next((t for t in self._tools() if t["name"] == name), None)
        if tool is None:
            raise HTTPException(404, f"There is no saved tool {name[:60]!r}.")
        if tool["problem"]:
            return f"{name} does not load: {tool['problem']} Its file is {tool['path']}; save it again mended."
        params = "\n".join(f"- {p['name']}: {KINDS[p['kind']]}, {p['default']!r} when not given"
                           + (f"; {p['about']}" if p["about"] else "") for p in tool["params"]) or "- none"
        return (f"{name}: {tool['doc'] or tool['line']}\n\nParameters:\n{params}\n\nCall it with tool='{name}' and "
                "args= its values; add into='a_name' to keep a table answer by name. Its code is "
                f"{tool['path']} in the workspace.")

    def call(self, name, args, call):
        return said(run(name, args, engine_url=call.engine_url()))

    def _checked(self, args) -> tuple[str, str, str, bool]:
        if name_too_long(args.get("name") or args.get("tool")):
            raise HTTPException(400, name_too_long(args.get("name") or args.get("tool")))
        name = clean_name(args.get("name") or args.get("tool"))
        if not name:
            raise HTTPException(400, "A tool needs a name: a lower-case word of 2 to 40 letters, digits and "
                                "underscores, such as gap_scan (not list, help, save or delete).")
        code = str(args.get("code") or args.get("source") or "")
        if not code.strip():
            raise HTTPException(400, f"Saving {name} needs its code: args={{'name', 'description', 'code'}}. "
                                + WRITING)
        description = " ".join(str(args.get("description") or "").split())[:200]
        try:
            tool = inspect(code, name)
        except Problem as wrong:
            # a refusal by rule carries the rule, so the model can write it again in one go, and says what the
            # person can do instead when what they wanted was the web
            raise HTTPException(400, f"{name} was not saved. {wrong}" + (f" {RULE}" if wrong.refused else "") + (
                f" {ON_THE_WEB}" if wrong.refused and "the internet" in str(wrong) else "")) from None
        if not tool["line"]:
            if len(description) < 8:
                raise HTTPException(400, f"{name} was not saved: it needs one line of what it does, as the first "
                                    "line of its docstring or as description.")
            code = '"""' + description.replace('"""', "'''") + '"""\n' + code
        replaced = (folder(Path(_now_engine().workspace())) / f"{name}.py").is_file()
        return name, code.replace("\r\n", "\n"), tool["line"] or description, replaced

    def ask(self, kind, name, args):
        if kind == "save":
            # A tool that would be refused is refused before the person is asked anything.
            tool, code, line, replaced = self._checked(args)
            return (f"{'Replace' if replaced else 'Save'} the tool {tool}: {short(line, 120)}", code)
        if kind == "delete":
            return (f"Delete the tool {name}", "")
        return (f"Run {name}", "")

    def save(self, args, call):
        name, code, line, replaced = self._checked(args)
        engine = _now_engine()
        path = folder(Path(engine.workspace())) / f"{name}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
        engine.push({"type": "tools_changed", "name": name, "saved": True, "replaced": replaced,
                     "door": str(getattr(call, "door", "") or "")})
        engine.push({"type": "workspace_changed", "path": f"{FOLDER}/{name}.py"})
        return (f"{'Replaced' if replaced else 'Saved'} the tool {name} ({FOLDER}/{name}.py): {line.rstrip('.')}. "
                f"It runs by name: my_tools with tool='{name}'. The person finds it in the Toolbox's Tools tab and as "
                f"/{name} in the chat's / menu. Run it once now with its defaults to check it works, then tell them its "
                "name and what it gave.")

    def delete(self, name, call):
        engine = _now_engine()
        path = folder(Path(engine.workspace())) / f"{name}.py"
        if not path.is_file():
            raise HTTPException(404, f"There is no saved tool {name[:60]!r}.")
        path.unlink()
        engine.push({"type": "tools_changed", "name": name, "saved": False})
        engine.push({"type": "workspace_removed", "path": f"{FOLDER}/{name}.py"})
        return f"Deleted the tool {name}."


PROVIDER = Saved()
my_tools.register_provider("", PROVIDER)
my_tools.register_into(_keeper)


def register(app, guard, json_body, ctx):
    """The Tools tab's routes (server.py, at start-up). A running tool reaches the Terminal over its own process's
    pipes (_serve), not through a route: it has no address to call."""
    global _engine
    _engine = ctx
    if ctx.hosted:
        return

    @app.get("/api/tools")
    def tools_list(request: Request):
        guard(request, False)
        return {"tools": [{k: v for k, v in t.items() if k != "doc"} for t in listing(Path(ctx.workspace()))],
                "folder": FOLDER}

    @app.post("/api/tools/run")
    async def tools_run(request: Request):
        # The person's own click (the Tools tab, the chat's / menu): what they run is their own file, so no card.
        guard(request)
        body = await json_body(request, 65536)
        from starlette.concurrency import run_in_threadpool
        name = str(body.get("name") or "").strip()
        given = body.get("args") if isinstance(body.get("args"), dict) else {}
        run_id = str(body.get("run") or "")[:40] or None          # the page's own id for this run, for its Stop
        answer = await run_in_threadpool(lambda: run(name, given, whole=False, run_id=run_id))
        answer["ok"] = True
        return answer

    @app.post("/api/tools/stop")
    async def tools_stop(request: Request):
        # The person's Stop under a run in the Tools tab (its run id), or every run of one tool (its name): the run
        # ends at once and whoever asked for it, a model included, is told it was stopped by the person
        guard(request)
        body = await json_body(request, 4096)
        ended = stop(str(body.get("run") or "")[:40], str(body.get("name") or "")[:40])
        return {"ok": True, "stopped": ended}

    @app.post("/api/tools/new")
    async def tools_new(request: Request):
        guard(request)
        body = await json_body(request, 4096)
        if name_too_long(body.get("name")):
            raise HTTPException(400, name_too_long(body.get("name")))
        name = clean_name(body.get("name"))
        if not name:
            raise HTTPException(400, "Give the tool a name: a lower-case word such as week_move (letters, digits and "
                                "underscores).")
        path = folder(Path(ctx.workspace())) / f"{name}.py"
        if path.exists():
            raise HTTPException(409, f"There is already a tool called {name}. Choose another name, or edit that one.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TEMPLATE, encoding="utf-8")
        ctx.push({"type": "tools_changed", "name": name, "saved": True, "made": True})
        return {"ok": True, "name": name, "path": f"{FOLDER}/{name}.py"}

    @app.get("/api/tools/kept")
    def tools_kept(request: Request):
        # The answers the assistant kept by name (MY DATA, Kept answers), so the Tools tab can offer to clear them
        guard(request, False)
        found = kept()
        return {"kept": found, "count": len(found), "folder": KEPT}

    @app.delete("/api/tools/kept")
    def tools_kept_clear(request: Request):
        guard(request, False)
        return {"ok": True, "removed": clear_kept(), "folder": KEPT}

    @app.delete("/api/tools/{name}")
    def tools_delete(name: str, request: Request):
        # The person's own Delete, asked once in the row: the file's text comes back so Undo can write it again.
        guard(request, False)
        path = folder(Path(ctx.workspace())) / f"{name}.py"
        if not NAME.fullmatch(name) or not path.is_file():
            raise HTTPException(404, f"There is no saved tool {name[:60]!r}.")
        content = path.read_text(encoding="utf-8", errors="replace")
        path.unlink()
        ctx.push({"type": "tools_changed", "name": name, "saved": False})
        return {"ok": True, "name": name, "path": f"{FOLDER}/{name}.py", "content": content}


def _retry_after(detail) -> float | None:
    """The seconds the data server asks a call to wait when a plan's calls a minute are used up (its 429's "Retry after
    N s"), when they are few enough for a tool to wait; else None."""
    found = re.search(r"\[429[^\]]*\].*?Retry after (\d+(?:\.\d+)?) ?s", str(detail or ""), re.S)
    if not found:
        return None
    seconds = float(found.group(1))
    return seconds if seconds <= 40 else None


def _decoded(text: str) -> dict:
    """The data server's answer as a tool's `terminal` hands it on: a table as CSV (the DataFrame's), JSON as a value,
    else the words."""
    frame, note = _frame(text)
    if frame is not None:
        return {"kind": "table", "csv": frame.to_csv(index=False), "note": note}
    try:
        return {"kind": "value", "value": json.loads(text)}
    except ValueError:
        return {"kind": "text", "text": text}
