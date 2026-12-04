"""Recognize and validate personal-model strategy artifacts without running them."""
import re

_FILENAME = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,79}\.py"
_FILE_FENCE = re.compile(r"```(?:python|py)[ \t]+file=(" + _FILENAME + r")", re.I)
_PRIOR_FILE = re.compile(r"^```(?:python|py)[ \t]+file=" + _FILENAME + r"[ \t]*$", re.M | re.I)
_DIRECT = re.compile(
    r"^(?:(?:please|can you|could you|would you|i want you to|let's)\s+)*"
    r"(?:build|write|create|generate|code|implement|draft|make|save|edit|update|revise|"
    r"modify|refactor|rewrite|improve|convert|fix|patch|develop|add|change|remove|replace)\b",
    re.I,
)
_STRATEGY = re.compile(r"\b(?:strateg(?:y|ies)|backtest)\b|\b[A-Za-z0-9_-]+\.py\b", re.I)
_EDIT = re.compile(r"\b(?:it|that|this|existing|instead|the (?:entry|exit|stop|risk|position))\b", re.I)
_FIRST_CLAUSE = re.compile(r"(?:[.!?](?:\s|$)|\n|\b(?:and )?(?:explain|describe|tell me|show me how)\b)", re.I)
_DEVICE = re.compile(r"(?:con|nul|aux|prn|com[1-9]|lpt[1-9])\.py", re.I)
_MAX_BYTES = 64 * 1024
AUTHOR_PROMPT = (
    " This user explicitly requested a strategy file. Write the complete runnable Python source inside "
    "a fenced block whose opening line is exactly ```python file=strategy.py, with the actual filename "
    "in place of strategy.py. Use one flat .py filename and close the block with a line containing only "
    "three backticks. For a revision, reuse the filename from the previous accepted answer unless the "
    "user requests a different one, and return the full revised source. Keep explanations outside the "
    "file. The terminal validates the source and saves it locally. Do not claim it ran or was tested "
    "unless a tool actually ran it. Do not encode arbitrary commands in the file."
)


def authoring_requested(messages, task):
    if task in ("chart", "chat", "review"):
        return False
    if task in ("author", "improve", "convert"):
        return True
    if messages[-1]["role"] != "user":
        return False
    request = messages[-1]["content"].strip()
    direct = _DIRECT.match(request)
    if not direct:
        return False
    clause = _FIRST_CLAUSE.split(request, maxsplit=1)[0]
    if _STRATEGY.search(clause):
        return True
    latest = next((m["content"] for m in reversed(messages[:-1]) if m["role"] == "assistant"), "")
    return bool(_EDIT.search(clause) and _PRIOR_FILE.search(latest))


class StrategyStream:
    """Parse line-start file fences from arbitrarily split provider tokens."""

    def __init__(self):
        self.buffer = ""
        self.sent = 0
        self.path = None
        self.source = []
        self.source_bytes = 0
        self.code_fence = False
        self.files_started = 0
        self.receipts = []
        self.answered = []

    def feed(self, delta):
        self.buffer += delta
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            yield from self.line(line + "\n")
        # A fence starts on its own line; normal source or prose can show
        # immediately without committing a potential split fence marker.
        tail = self.buffer.lstrip()
        if tail and not tail.startswith("`"):
            yield from self.emit(self.buffer[self.sent:])
            self.sent = len(self.buffer)

    def line(self, line):
        text = line.strip()
        suffix = line[self.sent:]
        self.sent = 0
        if self.path:
            if text == "```":
                yield from self.close()
            else:
                yield from self.emit(suffix)
            return
        match = _FILE_FENCE.fullmatch(text)
        if match and not self.code_fence and not _DEVICE.fullmatch(match[1]) and self.files_started < 4:
            self.path = match[1]
            self.files_started += 1
            self.source = []
            self.source_bytes = 0
            yield {"type": "file_start", "path": self.path}
            return
        if text.startswith("```"):
            self.code_fence = not self.code_fence
        yield from self.emit(suffix)

    def emit(self, text):
        if not text:
            return
        if not self.path:
            self.answered.append(text)
            yield {"type": "text", "text": text}
            return
        self.source_bytes += len(text.encode("utf-8"))
        if self.source_bytes <= _MAX_BYTES:
            self.source.append(text)
            yield {"type": "file_delta", "path": self.path, "text": text}

    def close(self):
        path, self.path = self.path, None
        yield {"type": "file_end", "path": path}
        source = "".join(self.source)
        try:
            if self.source_bytes > _MAX_BYTES:
                raise ValueError("The strategy exceeds 64 KB.")
            if not source.strip():
                raise ValueError("The model returned an empty strategy.")
            compile(source, path, "exec", dont_inherit=True)
        except SyntaxError as exc:
            yield {"type": "file_error", "path": path, "message": f"Python syntax error on line {exc.lineno or 1}."}
        except (ValueError, RecursionError):
            message = ("The strategy exceeds 64 KB." if self.source_bytes > _MAX_BYTES
                       else "The model returned invalid or empty Python source.")
            yield {"type": "file_error", "path": path, "message": message}
        else:
            self.answered.append(f"```python file={path}\n{source}```\n")
            self.receipts.append({"type": "file_saved", "path": path, "bytes": self.source_bytes})

    def finish(self):
        if self.buffer:
            yield from self.line(self.buffer)
        if self.path:
            yield {"type": "file_error", "path": self.path, "message": "The model left the strategy file incomplete."}
            self.path = None
