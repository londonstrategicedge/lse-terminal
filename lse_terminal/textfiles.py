"""The text files the engine reads and writes are UTF-8 on every platform.

Read or written with no encoding, a file takes the machine's own: cp1252 on Windows (and ASCII under a C locale on
Linux), which cannot hold "→" or most of the world's letters. On Windows the agents' GUIDE.md died on its first
arrow, and CLAUDE.md, AGENTS.md, GEMINI.md and QWEN.md, written after it, were never written again (found
2026-12-05 in the public 0.1.13 and the Demo). Every text read and write of the engine names UTF-8 or comes here;
tests/test_text_files.py holds the engine to that.

A file that an older engine wrote in the machine's own encoding still reads: UTF-8 first, then that encoding, so a
user's custom instructions or strategy saved before this change keep their accents.
"""
from __future__ import annotations

import locale
from pathlib import Path


def machine_encoding() -> str:
    """The machine's own code page, the one an older engine wrote in (cp1252 on a western Windows). Python's UTF-8
    mode does not change it: locale.getencoding (3.11 and later), else the preferred encoding."""
    get = getattr(locale, "getencoding", None)
    return (get() if get else locale.getpreferredencoding(False)) or "utf-8"


def read_text(path) -> str:
    """A text file as UTF-8, else (written by an older engine on this machine) in the machine's own encoding."""
    p = Path(path)
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return p.read_text(encoding=machine_encoding(), errors="replace")
