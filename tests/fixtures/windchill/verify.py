"""Validate a Windows subset run against the matching 83-model report."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = "org/example/model"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=["10.2", "11", "12"])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    toolkit = HERE.parents[2] / "vm" / ("windchill-model-toolkit-" + args.version)
    with (toolkit / "docs/regression-83.csv").open(encoding="utf-8-sig") as f:
        hashes = {r["path"]: r["after_sha256"] for r in csv.DictReader(f)}
    models = {p.stem for p in (HERE / "models").glob("*.java")}
    if len(models) != 23:
        parser.error("expected 23 input models")
    expected = set()
    for name in models:
        expected.update([f"src/{PKG}/{name}.java", f"src_gen/{PKG}/_{name}.java",
                         f"codebase/{PKG}/{name}.class", f"codebase/{PKG}/_{name}.class",
                         f"codebase/{PKG}/{name}.ClassInfo.ser"])
        for op in ("create", "drop"):
            for kind in ("Table", "Index"):
                path = f"db/sql3/{PKG}/{op}_{name}_{kind}.sql"
                if path in hashes:
                    expected.add(path)
    errors = []
    for path in sorted(expected):
        file = args.output / path
        if not file.is_file() or sha256(file.read_bytes()).hexdigest() != hashes.get(path):
            errors.append(path)
    for action, op in (("Make", "create"), ("Drop", "drop")):
        for kind in ("Table", "Index"):
            path = f"db/sql3/{PKG}/{action}_pkg_model_{kind}.sql"
            refs = ["@" + p[len("db/sql3/"):] for p in expected
                    if p.startswith(f"db/sql3/{PKG}/{op}_") and p.endswith(f"_{kind}.sql")]
            file = args.output / path
            if not file.is_file() or sorted(file.read_text().splitlines()) != sorted(refs):
                errors.append(path)
            expected.add(path)
    actual = {p.relative_to(args.output).as_posix() for p in args.output.rglob("*") if p.is_file()}
    errors.extend(sorted(actual - expected))
    if errors:
        parser.error("missing, changed or unexpected files: " + ", ".join(errors))
    print(f"WC{args.version}: {len(expected)-4} hashes and 4 SQL reference lists OK")


if __name__ == "__main__":
    main()
