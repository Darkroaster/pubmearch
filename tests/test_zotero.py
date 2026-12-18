"""Opt-in round trip through a local instance of Zotero's official import translators."""

import json
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen

import pytest
from Bio import Entrez

from pubmearch.citations import export
from pubmearch.library import Library
from pubmearch.pubmed_searcher import PubMedSearcher

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.skipif(
    os.getenv("PUBMEARCH_ZOTERO") != "1", reason="Requires Zotero translation server"
)
@pytest.mark.parametrize("format", ["ris", "bibtex"])
def test_zotero_import(format, tmp_path):
    expected = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
    parser = PubMedSearcher(email="test@example.org", results_dir=tmp_path)
    with (FIXTURES / "pubmed.xml").open("rb") as stream:
        articles = [parser._parse_pubmed_record(r) for r in Entrez.read(stream)["PubmedArticle"]]
    path = tmp_path / "citations.json"
    path.write_text(json.dumps({"articles": articles}), encoding="utf-8")
    library = Library(tmp_path / "zotero.sqlite3")
    library.import_json(path)
    output = export(library, tmp_path, format)
    request = Request(
        "http://127.0.0.1:1969/import",
        data=(tmp_path / output["filename"]).read_bytes(),
        headers={"Content-Type": "text/plain; charset=utf-8"},
    )
    with urlopen(request, timeout=30) as response:
        records = json.load(response)
    # Zotero maps each RIS N1 field to a separate child note.
    papers = [r for r in records if r["itemType"] == "journalArticle"]
    notes = [r for r in records if r["itemType"] == "note"]
    assert len(papers) == len(expected)
    assert len(notes) == (len(expected) if format == "ris" else 0)
    assert len(papers) + len(notes) == len(records)
    indexed = {record["DOI"].lower(): record for record in papers}
    assert set(indexed) == {r["doi"] for r in expected.values()}
    for pmid, row in expected.items():
        item = indexed[row["doi"]]
        assert item["title"].rstrip(".") == row["title"].rstrip(".")
        assert item["url"] == f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
        assert item["creators"][0]["lastName"] == row["authors"][0].split()[0]
        if format == "ris":
            children = [note for note in notes if note["parentItem"] == item["key"]]
            assert len(children) == 1
            assert re.search(rf"PMID:\s*{pmid}\b", children[0]["note"])
