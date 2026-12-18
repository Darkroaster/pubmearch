"""Local article identities, versioned metadata and atomic search history."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .nbib import read_nbib

_SCHEMA = """
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY, pmid TEXT UNIQUE, doi TEXT,
    merged_into INTEGER REFERENCES articles(id),
    version_id INTEGER NOT NULL REFERENCES versions(id),
    CHECK (pmid IS NOT NULL OR doi IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS by_doi ON articles(doi);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, created_utc TEXT NOT NULL,
    kind TEXT NOT NULL, source TEXT NOT NULL, stats TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_source ON runs(kind, source);
CREATE TABLE IF NOT EXISTS members (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    article_id INTEGER NOT NULL REFERENCES articles(id),
    version_id INTEGER NOT NULL REFERENCES versions(id),
    position INTEGER NOT NULL, is_new INTEGER NOT NULL,
    PRIMARY KEY(run_id, article_id)
);
PRAGMA user_version = 1;
"""


def normalize(row: dict) -> dict:
    """Use a PubMed ID first. Never guess a match from the title."""
    if not isinstance(row, dict):
        raise ValueError("Each article must be a JSON object")
    pmid = str(row.get("pmid") or "").strip()
    doi = str(row.get("doi") or "").strip().lower()
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi)
    if pmid and not re.fullmatch(r"[1-9][0-9]*", pmid):
        raise ValueError("Invalid PMID")
    if doi and not re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi):
        raise ValueError("Invalid DOI")
    if not pmid and not doi:
        raise ValueError("An article needs a PMID or DOI")
    for field in ("keywords", "authors"):
        values = row.get(field, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError(f"{field} must be an array of strings")
    names = row.get("author_names", [])
    if not isinstance(names, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair)
        for pair in names
    ):
        raise ValueError("author_names must contain family/given name pairs")
    return {**row, "pmid": pmid, "doi": doi}


def _metadata(db, article):
    return json.loads(
        db.execute("SELECT data FROM versions WHERE id=?", (article["version_id"],)).fetchone()[0]
    )


def _store(db, row, refresh, aliases):
    """Resolve one identity and retain immutable metadata for previous runs."""
    data = normalize(row)
    pmid, doi = data["pmid"], data["doi"]
    match = db.execute("SELECT * FROM articles WHERE pmid=?", (pmid,)).fetchone()
    if match and len(row) == 1 and pmid:
        return match["id"], False, False
    conflict = False
    related = None
    if doi:
        candidates = db.execute(
            "SELECT * FROM articles WHERE doi=? AND merged_into IS NULL", (doi,)
        ).fetchall()
        if not pmid and len(candidates) > 1:
            raise ValueError(f"Ambiguous DOI {doi} has multiple PMIDs. Supply the PMID.")
        if not match and len(candidates) == 1 and (not pmid or not candidates[0]["pmid"]):
            match = candidates[0]
        elif match and not match["doi"] and len(candidates) == 1 and not candidates[0]["pmid"]:
            # An incoming pair connects two previously separate, incomplete identities.
            # Retain the DOI-only row for older snapshots, not for current exports.
            secondary = candidates[0]
            related = _metadata(db, secondary)
            aliases[secondary["id"]] = match["id"]
            db.execute(
                "UPDATE articles SET merged_into=? WHERE id=?", (match["id"], secondary["id"])
            )
        conflict = any(item["pmid"] and pmid and item["pmid"] != pmid for item in candidates)
    if match:
        old = _metadata(db, match)
        if doi and match["doi"] and match["doi"] != doi:
            conflict = True
        # Imports only fill gaps. An explicit PubMed refresh can replace nonempty fields.
        merged = {**old}
        for key, value in data.items():
            if value and (refresh or not old.get(key)):
                merged[key] = value
        if related:
            for key, value in related.items():
                if value and not merged.get(key):
                    merged[key] = value
        if merged == old:
            return match["id"], False, conflict
        data = merged
    version = db.execute(
        "INSERT INTO versions(data) VALUES (?)", (json.dumps(data, ensure_ascii=False),)
    ).lastrowid
    params = (data["pmid"] or None, data["doi"] or None, version)
    if match:
        db.execute(
            "UPDATE articles SET pmid=?, doi=?, version_id=? WHERE id=?", (*params, match["id"])
        )
        return match["id"], False, conflict
    item_id = db.execute(
        "INSERT INTO articles(pmid,doi,version_id) VALUES (?,?,?)", params
    ).lastrowid
    return item_id, True, conflict


class Library:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                        raise ValueError(
                            "Choose an empty database or an existing Pubmearch library"
                        )
                    for statement in _SCHEMA.split(";"):
                        if statement.strip():
                            db.execute(statement)
                db.commit()
            elif version != 1:
                raise ValueError("Unsupported Pubmearch database version")
            with db:
                yield db

    def _cached(self, ids):
        cached = set()
        with self.connect() as db:
            for start in range(0, len(ids), 500):
                batch = ids[start : start + 500]
                marks = ",".join("?" for _ in batch)
                cached.update(
                    r[0]
                    for r in db.execute(f"SELECT pmid FROM articles WHERE pmid IN ({marks})", batch)
                )
        return cached

    def sync(self, searcher, term: str, max_results: int = 1000, refresh: bool = False):
        ids = searcher.search_ids(term, max_results)
        cached = set() if refresh else self._cached(ids)
        missing = [p for p in ids if p not in cached]
        # Complete network I/O before acquiring the SQLite writer lock.
        fetched = searcher.fetch_ids(missing)
        fresh = {row["pmid"]: row for row in fetched}
        if len(fetched) != len(missing) or set(fresh) != set(missing):
            raise ValueError("Incomplete download. Sync was not saved.")
        rows = [fresh.get(p, {"pmid": p}) for p in ids]
        return self._save("pubmed", term, rows, len(ids), len(fetched), refresh)

    def import_nbib(self, path: Path):
        rows = read_nbib(path)
        # The file may contain only a selection. Never infer a live query or delta.
        return self._save("import", path.name, rows, len(rows), 0, False)

    def import_json(self, path: Path):
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
            raise ValueError("Expected a Pubmearch JSON object with an articles list")
        rows = payload["articles"]
        metadata = payload.get("metadata", {})
        if not isinstance(metadata, dict) or metadata.get("article_count", len(rows)) != len(rows):
            raise ValueError("Article count does not match the file")
        total = metadata.get("total_hits", len(rows))
        if not isinstance(total, int) or total < len(rows):
            raise ValueError("Invalid total_hits")
        return self._save("import", path.name, rows, total, 0, False)

    def _save(self, kind, source, rows, total, fetched, refresh):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # First observed for this exact query, even if another query cached it earlier.
            seen = set()
            if kind == "pubmed":
                seen = {
                    r[0]
                    for r in db.execute(
                        """SELECT DISTINCT m.article_id FROM members m JOIN runs r ON r.id=m.run_id
                       WHERE r.kind=? AND r.source=?""",
                        (kind, source),
                    )
                }
            identities = []
            created_ids = set()
            aliases = {}
            conflicts = 0
            for row in rows:
                item, created, conflict = _store(db, row, refresh, aliases)
                if created:
                    created_ids.add(item)
                conflicts += conflict
                identities.append(item)
            for secondary, target in aliases.items():
                if secondary not in created_ids:
                    created_ids.discard(target)
                created_ids.discard(secondary)
            members = {}
            for identity in identities:
                item = aliases.get(identity, identity)
                members[item] = item not in seen if kind == "pubmed" else item in created_ids
            stats = {
                "total_hits": total,
                "received_count": len(rows),
                "article_count": len(members),
                "new_count": sum(members.values()),
                "inserted_count": len(created_ids),
                "linked_count": len(aliases),
                "duplicate_count": len(rows) - len(members),
                "doi_conflicts": conflicts,
                "fetched_count": fetched,
                "truncated": total > len(rows),
            }
            timestamp = datetime.now(timezone.utc).isoformat()
            run_id = db.execute(
                "INSERT INTO runs(created_utc,kind,source,stats) VALUES (?,?,?,?)",
                (timestamp, kind, source, json.dumps(stats)),
            ).lastrowid
            db.executemany(
                """INSERT INTO members(run_id,article_id,version_id,position,is_new)
                   SELECT ?,id,version_id,?,? FROM articles WHERE id=?""",
                ((run_id, i, flag, item) for i, (item, flag) in enumerate(members.items())),
            )
            return {
                "run_id": run_id,
                "created_utc": timestamp,
                "kind": kind,
                "source": source,
                **stats,
            }

    def repeat_term(self, run_id: int):
        info = self.run_info(run_id)
        if info["kind"] != "pubmed":
            raise ValueError("Use a PubMed run_id from library_history")
        return info["source"]

    def run_info(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown run_id")
            return _run_info(row)

    def history(self, limit=20, offset=0):
        _page(limit, offset)
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)
            )
            return {
                "library_count": db.execute(
                    "SELECT count(*) FROM articles WHERE merged_into IS NULL"
                ).fetchone()[0],
                "run_count": db.execute("SELECT count(*) FROM runs").fetchone()[0],
                "runs": [_run_info(row) for row in rows],
            }

    def records(self, run_id=None, new_only=False, limit=None, offset=0):
        """Stream full records, in input order for a run or insertion order for the library."""
        if new_only and run_id is None:
            raise ValueError("new_only requires a run_id")
        with self.connect() as db:
            if run_id is None:
                sql = """SELECT v.data FROM articles a JOIN versions v ON a.version_id=v.id
                         WHERE a.merged_into IS NULL ORDER BY a.id"""
                params = ()
            else:
                if not db.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
                    raise ValueError("Unknown run_id")
                sql = """SELECT v.data FROM members m JOIN versions v ON m.version_id=v.id
                         WHERE m.run_id=? AND m.is_new>=? ORDER BY m.position"""
                params = (run_id, int(new_only))
            if limit is not None:
                _page(limit, offset)
                sql += " LIMIT ? OFFSET ?"
                params += (limit, offset)
            for row in db.execute(sql, params):
                yield json.loads(row[0])


def _run_info(row):
    return {
        "run_id": row["id"],
        "created_utc": row["created_utc"],
        "kind": row["kind"],
        "source": row["source"],
        **json.loads(row["stats"]),
    }


def _page(limit, offset):
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Use limit 1-100 and offset >= 0")
