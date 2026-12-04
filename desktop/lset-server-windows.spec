# The Windows release uses the same runtime files as the other desktop builds.
from pathlib import Path
import runpy

desktop = Path(SPECPATH)
runpy.run_path(str(desktop / "release_build_guard.py"))["verify"](desktop.parent)
shared_spec = desktop / "pyi-spec" / "lset-server.spec"
SPECPATH = str(shared_spec.parent)
exec(compile(shared_spec.read_bytes(), str(shared_spec), "exec"))
