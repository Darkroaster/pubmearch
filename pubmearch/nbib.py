"""Offline ingestion of PubMed's Citation manager export (MEDLINE text)."""

import re
from pathlib import Path

from Bio import Medline


def _article(record, index):
    pmid = record.get("PMID", "").strip()
    title = record.get("TI", "").strip()
    # PubMed Citation manager terminates each record with its source citation.
    if not re.fullmatch(r"[1-9][0-9]*", pmid) or not title or not record.get("SO"):
        raise ValueError(f"Invalid or incomplete PubMed NBIB record {index}. Check PMID, TI and SO.")

    names = []
    for name in record.get("FAU") or record.get("AU", []):
        family, _, given = name.partition(", ")
        names.append([family, given])
    names.extend([group, ""] for group in record.get("CN", []))

    ids = [*record.get("AID", []), record.get("LID", "")]
    match = re.search(r"(?:^|\s)(10\.\d{4,9}/\S+)\s+\[doi\]", " ".join(ids), re.I)
    headings = [s.split("/", 1)[0].strip("*") for s in record.get("MH", [])]
    return {
        "pmid": pmid,
        "doi": match[1] if match else "",
        "title": title,
        "authors": [" ".join(pair).strip() for pair in names],
        "author_names": names,
        "journal": record.get("JT") or record.get("TA", ""),
        "publication_date": record.get("DP", ""),
        "electronic_date": record.get("DEP", ""),
        "volume": record.get("VI", ""),
        "issue": record.get("IP", ""),
        "pages": record.get("PG", ""),
        "abstract": record.get("AB", ""),
        "keywords": list(dict.fromkeys(headings + record.get("OT", []))),
    }


def read_nbib(path: Path) -> list[dict]:
    """Parse the entire export before starting a database transaction."""
    try:
        with path.open(encoding="utf-8-sig") as stream:
            rows = [_article(row, i) for i, row in enumerate(Medline.parse(stream), 1)]
    except (UnicodeError, KeyError, IndexError, AttributeError) as exc:
        raise ValueError("Expected a UTF-8 PubMed Citation manager .nbib file") from exc
    if not rows:
        raise ValueError("Empty PubMed NBIB file")
    return rows
