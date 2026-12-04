"""Check the pinned Windows sidecar inputs before PyInstaller analysis."""

from importlib import metadata, util
from pathlib import Path

from packaging.requirements import Requirement


# Distribution names and their actual import paths occasionally differ.
MODULES = {"async-rithmic": "async_rithmic", "protobuf": "google.protobuf"}


def verify(manifest):
    requirements = [
        Requirement(line) for line in Path(manifest).read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not requirements:
        raise RuntimeError("Windows freeze requirements are empty")
    for requirement in requirements:
        name = requirement.name
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError as error:
            raise RuntimeError(f"Install Windows freeze requirement {requirement}") from error
        if dist.version not in requirement.specifier:
            raise RuntimeError(f"Windows freeze requires {requirement}, found {name} {dist.version}")
        module = MODULES.get(name, name)
        try:
            spec = util.find_spec(module)
        except ModuleNotFoundError:
            spec = None
        package = Path(dist.locate_file(module.replace(".", "/"))).resolve()
        if spec is None or not spec.origin or not Path(spec.origin).resolve().is_relative_to(package):
            raise RuntimeError(f"Windows freeze import {module} is missing or shadows {name} {dist.version}")
        for declaration in dist.requires or ():
            dependency = Requirement(declaration)
            if dependency.marker and not dependency.marker.evaluate({"extra": ""}):
                continue
            try:
                version = metadata.version(dependency.name)
            except metadata.PackageNotFoundError:
                version = None
            if version is None or version not in dependency.specifier:
                raise RuntimeError(
                    f"Windows freeze dependency {requirement} requires {dependency}, "
                    f"found {version or 'no installation'}"
                )
        print(f"Windows freeze input {name}=={dist.version}")
