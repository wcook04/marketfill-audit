"""Check repository file roles and the shipped distribution contents."""

import argparse
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "marketfill_audit"
SOURCE = f"src/{PACKAGE}/"
ROOT_FILES = {".gitignore", "CONTRIBUTING.md", "LICENSE", "README.md", "SECURITY.md", "pyproject.toml"}
EXAMPLE_INPUTS = {
    "examples/paired-quote.json",
    "examples/rule-risk.json",
    "examples/payroll-vintages/decisions.csv",
    "examples/payroll-vintages/features.csv",
}
LICENSE_FILES = {
    "LICENSE",
    "docs/data-and-licenses.md",
}
REQUIRED = ROOT_FILES | EXAMPLE_INPUTS | LICENSE_FILES | {
    ".github/workflows/ci.yml",
    "docs/README.md",
    "docs/book-csv.md",
    "docs/feature-links.md",
    "examples/README.md",
    "examples/openmarket-btc/README.md",
    "examples/openmarket-btc/reproduce.py",
    "examples/payroll-vintages/README.md",
    "examples/payroll-vintages/reproduce.py",
    f"{SOURCE}__init__.py",
    f"{SOURCE}cli.py",
    "tools/check_layout.py",
}


def repository_paths(index_only):
    arguments = ["git", "ls-files", "-z", "--cached"]
    if not index_only:
        arguments.extend(("--others", "--exclude-standard"))
    output = subprocess.check_output(arguments, cwd=ROOT)
    paths = {os.fsdecode(name) for name in output.split(b"\0") if name}
    if index_only:
        return paths
    return {name for name in paths if (ROOT / name).exists() or (ROOT / name).is_symlink()}


def allowed_path(name):
    path = PurePosixPath(name)
    parts = path.parts
    if name in ROOT_FILES:
        return True
    if parts[:2] == (".github", "workflows"):
        return len(parts) == 3 and path.suffix in {".yaml", ".yml"}
    if parts[:2] == ("src", PACKAGE):
        return path.suffix == ".py" and parts[2:3] != ("examples",)
    if parts[0] == "docs":
        return path.suffix == ".md"
    if parts[0] in {"tests", "tools"}:
        return path.suffix == ".py"
    if name == "examples/README.md":
        return True
    if parts[:2] == ("examples", "openmarket-btc"):
        return len(parts) == 3 and path.name in {"README.md", "reproduce.py"}
    if parts[:2] == ("examples", "payroll-vintages"):
        return len(parts) == 3 and path.name in {"decisions.csv", "features.csv", "README.md", "reproduce.py"}
    return len(parts) == 2 and parts[0] == "examples" and path.suffix == ".json"


def compare_inventory(label, expected, actual):
    return [f"{label}: missing {name}" for name in sorted(expected - actual)] + [
        f"{label}: unexpected {name}" for name in sorted(actual - expected)
    ]


def check_distributions(directory, files):
    sdists = list(directory.glob("*.tar.gz"))
    wheels = list(directory.glob("*.whl"))
    if len(sdists) != 1 or len(wheels) != 1:
        return [f"{directory}: expected one source archive and one wheel"]

    with tarfile.open(sdists[0], "r:gz") as archive:
        prefix = sdists[0].name.removesuffix(".tar.gz") + "/"
        members = {member.name for member in archive.getmembers() if member.isfile()}
        source_inventory = {prefix + name for name in files | {"PKG-INFO"}}
        issues = compare_inventory("source archive", source_inventory, members)
        for name in sorted((EXAMPLE_INPUTS | LICENSE_FILES) & files):
            if prefix + name in members:
                with archive.extractfile(prefix + name) as stream:
                    if stream.read() != (ROOT / name).read_bytes():
                        issues.append(f"source archive: bytes differ for {name}")

    with zipfile.ZipFile(wheels[0]) as archive:
        names = {name for name in archive.namelist() if not name.endswith("/")}
        dist_info = {name.split("/", 1)[0] for name in names if ".dist-info/" in name}
        if len(dist_info) != 1:
            return issues + ["wheel: expected one .dist-info directory"]
        dist_info = dist_info.pop()
        expected = {name.removeprefix("src/"): name for name in files if name.startswith(SOURCE)}
        expected.update({f"{PACKAGE}/{name}": name for name in EXAMPLE_INPUTS})
        expected.update({f"{dist_info}/licenses/{name}": name for name in LICENSE_FILES})
        metadata = {name for name in names if name.startswith(f"{dist_info}/") and "/licenses/" not in name}
        issues.extend(compare_inventory("wheel", set(expected), names - metadata))
        for packaged, original in sorted(expected.items()):
            if packaged in names and archive.read(packaged) != (ROOT / original).read_bytes():
                issues.append(f"wheel: bytes differ for {packaged}")
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--index", action="store_true", help="check the Git index without reading working files")
    mode.add_argument("--dist", type=Path, help="also verify the built source archive and wheel")
    args = parser.parse_args(argv)
    try:
        files = repository_paths(args.index)
        issues = [f"required file is missing: {name}" for name in sorted(REQUIRED - files)]
        issues.extend(f"path has no repository role: {name}" for name in sorted(files) if not allowed_path(name))
        if not args.index:
            issues.extend(f"expected a regular file: {name}" for name in sorted(files)
                          if not (ROOT / name).is_file() or (ROOT / name).is_symlink())
        if args.dist and not issues:
            issues.extend(check_distributions(args.dist, files))
    except (OSError, subprocess.CalledProcessError, tarfile.TarError, zipfile.BadZipFile) as error:
        issues = [str(error)]
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    print(f"Checked {len(files)} repository paths" + (" and both distributions" if args.dist else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
