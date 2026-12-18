"""Real NCBI metadata through Biopython, with no network during replay."""

import json
from pathlib import Path

import pytest
from Bio import Entrez

from pubmearch.analyzer import PubMedAnalyzer
from pubmearch.pubmed_searcher import PubMedSearcher

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture
def articles(tmp_path, monkeypatch):
    def no_download(*args, **kwargs):
        pytest.fail("Offline tests must use the DTD bundled with Biopython")

    monkeypatch.setattr("Bio.Entrez.Parser.urlopen", no_download)
    parser = PubMedSearcher(email="test@example.org", results_dir=tmp_path)
    with (FIXTURES / "pubmed.xml").open("rb") as source:
        records = Entrez.read(source)["PubmedArticle"]
    rows = [parser._parse_pubmed_record(record) for record in records]
    assert len(rows) == len(EXPECTED)
    assert {row["pmid"] for row in rows} == set(EXPECTED)
    return rows


@pytest.mark.parametrize("pmid", EXPECTED)
def test_citation_fields(articles, pmid):
    row = next(row for row in articles if row["pmid"] == pmid)
    assert {key: row[key] for key in EXPECTED[pmid]} == EXPECTED[pmid]
    assert row["abstract"] == ""
    if pmid == "33849035":
        assert row["author_names"][-1] == ["NOBLE Study Investigators", ""]
    if pmid == "31452104":
        assert row["author_names"][1] == ["de Azevedo", "Walter Filgueira"]


def test_golden_periods_and_keyword_trends(articles):
    analyzer = PubMedAnalyzer()
    monthly = analyzer.analyze_publication_count(articles, 1)
    assert monthly["periods"] == ["1975-P6", "2008-P4", "2009-P6", "2015-P5"]
    assert monthly["counts"] == [1, 1, 1, 1]
    assert monthly["excluded_date_count"] == 2
    annual = analyzer.analyze_publication_count(articles, 12)
    assert annual["total_publications"] == 6
    assert annual["excluded_date_count"] == 0
    keywords = analyzer.analyze_research_keywords(articles, top_n=1)
    assert keywords["top_keywords"] == [{"keyword": "Animals", "count": 3}]
    assert keywords["trends"]["months"] == ["1975-06", "2008-04", "2009-06", "2015-05"]
    assert keywords["trends"]["counts"][0]["monthly_counts"] == [1, 1, 0, 1]
    assert keywords["trends"]["excluded_date_count"] == 2
