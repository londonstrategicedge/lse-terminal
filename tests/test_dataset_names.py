"""pd.read_csv("AAPL_1M") in the Terminal's own Python reads the library file.

The WORKSPACE console, RUN and the assistant's run_python run in the
workspace folder; imports live in <config>/data. These hold the name lookup,
what it must leave alone, the one-shot import hook, and the two real doors
(`cli.py --run-script` and `--repl`) end to end in a child process.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from lse_terminal import dataset_names
from lse_terminal.providers import userdata

ROOT = Path(__file__).resolve().parents[1]

CANDLES = "time,open,high,low,close,volume\n" + "\n".join(
    f"2026-12-01 14:{m:02d}:00,190.{m:02d},191,189,190.5,{1000 + m}" for m in range(30, 60))
SERIES = "date,value\n2026-01-01,1.5\n2026-02-01,2.5\n"


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A settings folder with three imports and an empty workspace as cwd."""
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "cfg"))
    userdata.import_csv("AAPL_1M", CANDLES)
    userdata.import_csv("MSFT_1M", CANDLES, name="Microsoft minute")
    userdata.import_csv("CPI", SERIES, kind="series", name="US inflation")
    workspace = tmp_path / "cfg" / "workspace"
    workspace.mkdir(parents=True)
    monkeypatch.chdir(workspace)
    return tmp_path / "cfg"


def stored(cfg: Path, symbol: str) -> str:
    return str((cfg / "data" / userdata.load_manifest()[symbol]["file"]).resolve())


@pytest.mark.parametrize("name,symbol", [
    ("AAPL_1M", "AAPL_1M"),                  # the symbol, as Copy code writes it
    ("AAPL_1M.csv", "AAPL_1M"),              # the name the explorer shows
    ("aapl_1m.csv", "AAPL_1M"),              # spelt in another case
    ("Microsoft minute", "MSFT_1M"),         # a shown name
    ("Microsoft minute.csv", "MSFT_1M"),
    ("MSFT_1M", "MSFT_1M"),
    ("US inflation.csv", "CPI"),
    (Path("AAPL_1M.csv"), "AAPL_1M"),        # a PathLike
])
def test_a_dataset_name_reads_its_library_file(library, name, symbol):
    assert dataset_names.library_path(name) == stored(library, symbol)


@pytest.mark.parametrize("name", [
    "NOPE", "AAPL", "../data/NOPE.csv", "https://example.com/AAPL_1M.csv",
    "s3://bucket/AAPL_1M", "", "   ", 7, None, b"AAPL_1M", io.StringIO("a\n1\n"),
])
def test_anything_else_reaches_pandas_unchanged(library, name):
    assert dataset_names.library_path(name) is None


def test_a_real_file_where_the_code_runs_always_wins(library):
    Path("AAPL_1M.csv").write_text("mine\n1\n")
    assert dataset_names.library_path("AAPL_1M.csv") is None
    # ...and the other spelling still finds the library's
    assert dataset_names.library_path("AAPL_1M") == stored(library, "AAPL_1M")
    reader = dataset_names.wrap_read_csv(pd.read_csv)
    assert list(reader("AAPL_1M.csv").columns) == ["mine"]


def test_a_name_two_datasets_share_is_refused_with_both(library):
    userdata.import_csv("AAPL_1M_B", CANDLES, name="Apple")
    userdata.import_csv("AAPL_1D", CANDLES, name="Apple")
    with pytest.raises(FileNotFoundError, match=r"AAPL_1D \(Apple\.csv\), AAPL_1M_B \(Apple\.csv\)"):
        dataset_names.library_path("Apple")
    # a stronger kind of match is not ambiguous: a symbol beats shown names,
    # and the others it also names are said
    userdata.import_csv("Apple", CANDLES)
    with pytest.warns(UserWarning, match=r"AAPL_1D \(Apple\.csv\), AAPL_1M_B \(Apple\.csv\)"):
        assert dataset_names.library_path("Apple") == stored(library, "Apple")


@pytest.fixture
def owners_library(tmp_path, monkeypatch):
    """Prefer the exact dataset symbol when several imports share a filename."""
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "cfg"))
    frame = pd.read_csv(io.StringIO(CANDLES))
    userdata.import_table("AAPL", frame, name="Apple", folder="Samples", source_ext=".parquet")
    for symbol in ("AAPL_1M", "AAPL_1M_2", "AAPL_1M_3"):
        userdata.import_table(symbol, frame, name="AAPL", folder="LSE", source_ext=".csv")
    userdata.import_table("ACA_1M", frame, name="ACA", folder="LSE", source_ext=".csv")
    workspace = tmp_path / "cfg" / "workspace"
    workspace.mkdir(parents=True)
    monkeypatch.chdir(workspace)
    return tmp_path / "cfg"


@pytest.mark.parametrize("name,symbol", [
    ("AAPL_1M", "AAPL_1M"), ("AAPL_1M_2", "AAPL_1M_2"), ("AAPL_1M_3.csv", "AAPL_1M_3"),
    ("ACA.csv", "ACA_1M"), ("ACA", "ACA_1M"), ("Apple.parquet", "AAPL"), ("Apple", "AAPL"),
])
def test_in_the_owners_library_each_file_has_a_name_that_reads_it(owners_library, name, symbol):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert dataset_names.library_path(name) == stored(owners_library, symbol)


def test_aapl_csv_as_the_explorer_shows_it_names_three_files_and_never_the_sample(owners_library):
    with pytest.raises(FileNotFoundError) as refused:
        dataset_names.library_path("AAPL.csv")
    said = str(refused.value)
    assert "is the name of 3 datasets" in said
    assert "AAPL_1M (LSE/AAPL.csv), AAPL_1M_2 (LSE/AAPL.csv), AAPL_1M_3 (LSE/AAPL.csv)" in said
    assert 'pd.read_csv("AAPL_1M")' in said
    assert "Apple" not in said


def test_aapl_reads_the_sample_by_its_symbol_and_says_what_else_is_called_so(owners_library):
    with pytest.warns(UserWarning) as said:
        assert dataset_names.library_path("AAPL") == stored(owners_library, "AAPL")
    assert str(said[0].message) == (
        "'AAPL' read AAPL (Samples/Apple.parquet). It also names AAPL_1M (LSE/AAPL.csv), "
        "AAPL_1M_2 (LSE/AAPL.csv), AAPL_1M_3 (LSE/AAPL.csv): read those by their symbol.")


def test_a_manifest_file_outside_the_data_folder_is_never_read(library):
    manifest = userdata.load_manifest()
    manifest["EVIL"] = {**manifest["AAPL_1M"], "symbol": "EVIL", "file": "../config.json"}
    userdata._save_manifest(manifest)
    (library / "config.json").write_text("{}")
    assert dataset_names.library_path("EVIL") is None


def test_no_library_at_all_is_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "never-made"))
    monkeypatch.chdir(tmp_path)
    assert dataset_names.library_path("AAPL_1M") is None


def test_read_csv_takes_the_name_by_position_or_keyword(library):
    reader = dataset_names.wrap_read_csv(pd.read_csv)
    assert reader("AAPL_1M").shape == (30, 6)
    assert reader(filepath_or_buffer="AAPL_1M.csv", usecols=["close"]).shape == (30, 1)
    assert reader(io.StringIO("a,b\n1,2\n")).shape == (1, 2)
    with pytest.raises(FileNotFoundError):
        reader("NOPE")
    # wrapping twice wraps once; pandas' own signature and help stay
    assert dataset_names.wrap_read_csv(reader) is reader
    assert reader.__wrapped__ is pd.read_csv
    assert reader.__doc__ == pd.read_csv.__doc__


def _child(args, cwd, cfg, stdin=None, timeout=120):
    env = {k: v for k, v in os.environ.items() if k != "LSE_API_KEY"}
    env.update(LSE_TERMINAL_CONFIG_DIR=str(cfg), PYTHONPATH=str(ROOT),
               PYTHONUTF8="1", HOME=str(cfg.parent))
    return subprocess.run([sys.executable, *args], cwd=cwd, env=env, input=stdin,
                          capture_output=True, text=True, timeout=timeout)


HOOK_PROBE = """
import sys
from lse_terminal.dataset_names import install, _AfterPandas, _Loader
install(); install()
assert "pandas" not in sys.modules, "install() must not import pandas"
assert sum(isinstance(f, _AfterPandas) for f in sys.meta_path) == 1
import pandas as pd
assert not any(isinstance(f, _AfterPandas) for f in sys.meta_path), "the hook stays"
assert not isinstance(pd.__loader__, _Loader) and not isinstance(pd.__spec__.loader, _Loader)
from pandas import read_csv
assert read_csv is pd.read_csv and getattr(read_csv, "_lse_dataset_names")
import pandas.io.parsers  # submodules import as before
print(pd.read_csv("AAPL_1M").shape, read_csv("AAPL_1M.csv")["close"].iloc[-1])
"""


def test_the_hook_wraps_pandas_on_its_first_import_and_leaves(library):
    run = _child(["-c", HOOK_PROBE], library / "workspace", library)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "(30, 6) 190.5"


def test_run_script_reads_a_dataset_by_name(library):
    script = library / "workspace" / "strategies" / "load.py"
    script.parent.mkdir()
    script.write_text('import pandas as pd\n'
                      'df = pd.read_csv("AAPL_1M")\n'
                      'print(df.shape, list(df.columns))\n')
    run = _child(["-m", "lse_terminal.cli", "--run-script", str(script)],
                 library / "workspace", library)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "(30, 6) ['ts', 'open', 'high', 'low', 'close', 'volume']"


def test_run_script_with_a_name_that_matches_nothing_fails_as_pandas_does(library):
    script = library / "workspace" / "missing.py"
    script.write_text('import pandas as pd\npd.read_csv("NOPE")\n')
    run = _child(["-m", "lse_terminal.cli", "--run-script", str(script)],
                 library / "workspace", library)
    assert run.returncode == 1
    assert "FileNotFoundError" in run.stderr and "'NOPE'" in run.stderr
    assert run.stderr.lstrip().startswith("Traceback")
    assert str(script) in run.stderr


def test_the_console_says_so_and_reads_a_dataset_by_name(library):
    run = _child(["-m", "lse_terminal.cli", "--repl"], library / "workspace", library,
                 stdin='import pandas as pd\nprint(pd.read_csv("AAPL_1M.csv").shape)\n')
    assert run.returncode == 0, run.stderr
    assert 'df = pd.read_csv("EURUSD")' in run.stderr      # the banner
    assert "(30, 6)" in run.stdout
