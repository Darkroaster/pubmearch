"""Run from an installed checkout with python benchmarks/library_sync.py."""

import argparse
import json
import platform
import sqlite3
import tempfile
import time
import tracemalloc
from pathlib import Path

from pubmearch.library import Library


class SyntheticSearch:
    def __init__(self, size):
        self.size = size

    def search_ids(self, term, limit):
        return [str(n + 1) for n in range(self.size)]

    def fetch_ids(self, ids):
        return [
            {
                "pmid": pmid,
                "title": f"Paper {pmid}",
                "abstract": pmid.ljust(1000, "a"),
                "keywords": ["AI"],
            }
            for pmid in ids
        ]


def benchmark(size):
    with tempfile.TemporaryDirectory() as directory:
        db = Library(Path(directory) / "benchmark.sqlite3")
        source = SyntheticSearch(size)
        metrics = {}
        for name, expected in [("initial", size), ("repeat", 0)]:
            tracemalloc.start()
            started = time.perf_counter()
            result = db.sync(source, "fixture", size)
            duration = time.perf_counter() - started
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            assert result["fetched_count"] == result["new_count"] == expected
            assert db.history()["library_count"] == size
            metrics[name] = {
                "seconds": round(duration, 3),
                "python_peak_mib": round(peak / 1024**2, 2),
                "fetched": result["fetched_count"],
                "database_bytes": db.path.stat().st_size,
            }
        with db.connect() as conn:
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
            assert conn.execute("SELECT count(*) FROM versions").fetchone()[0] == size
        return {
            "size": size,
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "os": platform.system(),
            **metrics,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=10000)
    args = parser.parse_args()
    if not 1 <= args.size <= 10000:
        parser.error("--size must be between 1 and 10000")
    print(json.dumps(benchmark(args.size), indent=2))
