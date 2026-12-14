"""Read JSON-RPC replies from the LSE data server, including batches and event streams."""
import itertools
import json


def reply_of(raw: str, content_type: str = "", want=None):
    """The JSON-RPC reply in an answer given as JSON or as an event stream: the one whose id is `want` (else the last
    reply in it: a stream may end with a note, which is not the answer). None when there is none. Raises ValueError
    when the answer is not JSON at all."""
    if "text/event-stream" in (content_type or "").lower():
        found = last = None
        for event in _events(raw.splitlines()):
            if isinstance(event, dict) and ("result" in event or "error" in event):
                last = event
                if want is not None and event.get("id") == want:
                    found = event
        return found or last
    reply = json.loads(raw)
    if isinstance(reply, list):         # a batch: the one asked for
        return next((r for r in reply if isinstance(r, dict) and (want is None or r.get("id") == want)), None)
    return reply if isinstance(reply, dict) else None


def _events(lines):
    """JSON messages of an event stream's lines, one per event (data lines joined; comments and ids passed over)."""
    data: list[str] = []
    for line in itertools.chain(lines, [""]):
        if line.endswith("\r"):
            line = line[:-1]
        if not line:
            if data:
                try:
                    yield json.loads("\n".join(data))
                except ValueError:
                    pass
                data = []
            continue
        if line.startswith("data:"):
            data.append(line[5:][1:] if line[5:].startswith(" ") else line[5:])
