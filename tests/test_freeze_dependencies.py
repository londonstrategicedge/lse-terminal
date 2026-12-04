import pytest

from desktop.freeze_dependencies import verify


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    layer = tmp_path / "pinned"
    package = layer / "fixture_freeze_package"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    info = layer / "fixture_freeze_package-1.0.dist-info"
    info.mkdir()
    metadata = info / "METADATA"
    metadata.write_text("Metadata-Version: 2.1\nName: fixture-freeze-package\nVersion: 1.0\n")
    manifest = tmp_path / "requirements.txt"
    manifest.write_text("fixture_freeze_package==1.0\n")
    monkeypatch.syspath_prepend(str(layer))
    return manifest, metadata


def test_guard_rejects_stale_distribution(inputs):
    manifest, _ = inputs
    verify(manifest)
    manifest.write_text("fixture_freeze_package==2.0\n")
    with pytest.raises(RuntimeError, match=r"requires fixture_freeze_package==2\.0, found fixture_freeze_package 1\.0"):
        verify(manifest)


def test_guard_rejects_shadowed_module(inputs, tmp_path, monkeypatch):
    manifest, _ = inputs
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "fixture_freeze_package.py").touch()
    monkeypatch.syspath_prepend(str(shadow))
    with pytest.raises(RuntimeError, match="shadows"):
        verify(manifest)


def test_guard_rejects_unsatisfied_dependency(inputs):
    manifest, metadata = inputs
    metadata.write_text(metadata.read_text() +
                        'Requires-Dist: lse-fixture-freeze-missing>=1\n')
    with pytest.raises(RuntimeError, match="no installation"):
        verify(manifest)
