"""Independent importers check the actual bytes saved for citation managers."""

import json

import bibtexparser
import pytest
import rispy

from pubmearch import citations
from pubmearch.library import Library


@pytest.fixture
def collection(tmp_path):
    rows = [
        {
            "pmid": "31452104",
            "doi": "https://doi.org/10.1234/Example",
            "title": "单细胞研究",
            "journal": "Example Journal",
            "authors": ["van Dijk Ana", "Study Group"],
            "author_names": [["van Dijk", "Ana"], ["Study Group", ""]],
            "publication_date": "2025 Feb",
            "volume": "4",
            "issue": "1",
            "pages": "20-27",
            "abstract": "First line\nER  - \nTY  - JOUR\nsecond line",
            "keywords": ["MeSH", "AI"],
        },
        {"doi": "10.1111/second", "title": "A & B: 25% {gain} #1", "authors": ["李明"]},
    ]
    path = tmp_path / "sample.json"
    path.write_text(json.dumps({"articles": rows}), encoding="utf-8")
    library = Library(tmp_path / "library.sqlite3")
    library.import_json(path)
    return library


def test_ris_round_trip(tmp_path, collection):
    output = citations.export(collection, tmp_path, "ris")
    text = (tmp_path / output["filename"]).read_text(encoding="utf-8")
    items = rispy.loads(text)
    assert len(items) == 2
    assert items[0]["type_of_reference"] == "JOUR"
    assert items[0]["title"] == "单细胞研究"
    assert items[0]["authors"][0] == "van Dijk, Ana"
    assert items[0]["doi"] == "10.1234/example"
    assert items[0]["keywords"] == ["MeSH", "AI"]
    assert items[0]["accession_number"] == "31452104"
    assert items[1]["title"] == "A & B: 25% {gain} #1"


def test_bibtex_round_trip(tmp_path, collection):
    output = citations.export(collection, tmp_path, "bibtex")
    text = (tmp_path / output["filename"]).read_text(encoding="utf-8")
    items = bibtexparser.loads(text).entries
    assert len(items) == 2
    assert items[0]["title"] == "单细胞研究"
    assert items[0]["author"] == "van Dijk, Ana and {Study Group}"
    assert items[0]["year"] == "2025"
    assert items[0]["doi"] == "10.1234/example"
    assert items[0]["pmid"] == "31452104"
    assert items[0]["pages"] == "20--27"
    assert items[1]["ID"].startswith("doi")
    assert r"\&" in items[1]["title"] and r"\%" in items[1]["title"]
