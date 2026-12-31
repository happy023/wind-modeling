"""Compare two complete modeling outputs, without normalizing bytes."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path


def manifest(root):
    if not root.is_dir():
        raise NotADirectoryError(root)
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    before, after = manifest(args.baseline), manifest(args.candidate)
    if not before:
        parser.error("empty baseline")
    changes = 0
    with args.report.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["path", "before_sha256", "after_sha256", "status"])
        for path in sorted(before.keys() | after.keys()):
            a, b = before.get(path), after.get(path)
            status = ("added" if not a else "missing" if not b else
                      "same" if a == b else "changed")
            writer.writerow([path, a, b, status])
            changes += a != b
    print(f"before={len(before)} after={len(after)} differences={changes}")
    return int(bool(changes))


if __name__ == "__main__":
    raise SystemExit(main())
