import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from pubmearch import citations, pubmed_searcher, server
from pubmearch.analyzer import PubMedAnalyzer
from pubmearch.library import Library
from pubmearch.pubmed_searcher import PubMedSearcher, SearchError


def article(pmid, doi="", **extra):
    return {"pmid": pmid, "doi": doi, "title": "Editorial", **extra}


def save(path, *rows, **meta):
    path.write_text(json.dumps({"articles": rows, "metadata": meta}), encoding="utf-8")
    return path


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path / "store" / "library.sqlite3")


@pytest.fixture
def api(tmp_path, monkeypatch, library):
    monkeypatch.setenv("NCBI_USER_EMAIL", "test@example.org")
    monkeypatch.setenv("PUBMEARCH_DB_PATH", str(library.path))
    monkeypatch.setattr(server, "results_dir", tmp_path)
    client = Mock()
    client.ids = ["1", "3"]
    client.esearch.side_effect = lambda **kw: Mock(
        data={"Count": str(len(client.ids)), "IdList": client.ids[: kw["retmax"]]}
    )
    client.read.side_effect = lambda handle: handle.data

    def fetch(id, **kwargs):
        rows = [
            {
                "MedlineCitation": {
                    "PMID": p,
                    "Article": {
                        "ArticleTitle": "Paper " + p,
                        "Journal": {
                            "Title": "Urology",
                            "JournalIssue": {
                                "PubDate": {"Year": "2021" if p == "2" else "2025", "Month": "Oct"},
                                "Volume": "8",
                                "Issue": "2",
                            },
                        },
                        "AuthorList": [
                            {"LastName": "van Dijk", "ForeName": "Ana"},
                            {"CollectiveName": "Study Group"},
                        ],
                        "Pagination": {"MedlinePgn": "21-29"},
                    },
                }
            }
            for p in reversed(id)
        ]
        return Mock(data={"PubmedArticle": rows})

    client.efetch.side_effect = fetch
    monkeypatch.setattr(pubmed_searcher, "Entrez", client)
    monkeypatch.setattr(pubmed_searcher, "require_network", lambda stage: None)
    return client


def sync(**kwargs):
    return asyncio.run(server.sync_pubmed(**kwargs))


def test_incremental_late_indexed_and_repeat(api, library):
    first = sync(advanced_search="A OR B", start_date="2020/01/01")
    assert first["success"] and first["new_count"] == first["inserted_count"] == 2
    assert [r["pmid"] for r in library.records(first["run_id"])] == ["1", "3"]
    repeat = sync(repeat_run_id=first["run_id"])
    assert (
        repeat["source"] == first["source"] == "(A OR B) AND (2020/01/01[PDAT] : 3000/12/31[PDAT])"
    )
    assert repeat["new_count"] == repeat["fetched_count"] == 0
    assert api.efetch.call_count == 1
    api.ids = ["2", "3"]
    later = sync(repeat_run_id=first["run_id"])
    assert later["new_count"] == later["inserted_count"] == later["fetched_count"] == 1
    assert api.efetch.call_args.kwargs["id"] == ["2"]
    assert [r["pmid"] for r in library.records(later["run_id"], True)] == ["2"]
    assert [r["pmid"] for r in library.records()] == ["1", "3", "2"]
    assert [r["pmid"] for r in library.records(later["run_id"])] == ["2", "3"]
    api.ids.append("1")
    assert sync(repeat_run_id=first["run_id"])["new_count"] == 0
    other = sync(advanced_search="a different topic")
    assert other["new_count"] == 3 and other["inserted_count"] == other["fetched_count"] == 0
    assert Library(library.path).history(limit=1, offset=1)["runs"][0]["run_id"] == 4


def test_atomic_failed_batch_and_retry(api, library):
    api.ids = [str(i) for i in range(1, 202)]
    fetch = api.efetch.side_effect

    def fail_second(**kw):
        if kw["id"][0] == "101":
            raise OSError("Interrupted")
        return fetch(**kw)

    api.efetch.side_effect = fail_second
    result = sync(advanced_search="A")
    assert not result["success"] and "101-200" in result["error"]
    assert library.history() == {"library_count": 0, "run_count": 0, "runs": []}
    api.efetch.side_effect = fetch
    assert sync(advanced_search="A")["new_count"] == 201
    assert [len(c.kwargs["id"]) for c in api.efetch.call_args_list[-3:]] == [100, 100, 1]


def test_wrong_pmid_same_size_aborts(api, library):
    api.efetch.side_effect = lambda **kw: Mock(
        data={"PubmedArticle": [{"MedlineCitation": {"PMID": p}} for p in ("1", "9")]}
    )
    assert not sync(advanced_search="A")["success"]
    assert library.history()["run_count"] == 0


@pytest.mark.parametrize("ids,limit", [(["1", "2"], 1), (["1", "1"], 2), (["?"], 2)])
def test_incomplete_search_does_not_start_fetch(ids, limit, api, library):
    api.ids = ids
    assert not sync(advanced_search="A", max_results=limit)["success"]
    api.efetch.assert_not_called()
    assert library.history()["run_count"] == 0


def test_empty_sync_and_export(api, library, tmp_path):
    api.ids = []
    result = sync(advanced_search="A")
    assert result["success"] and result["article_count"] == 0
    assert library.history()["run_count"] == 1
    assert citations.export(library, tmp_path, "ris", result["run_id"])["filename"] is None
    assert not list(tmp_path.glob("*.ris"))
    api.efetch.assert_not_called()


def test_refresh_keeps_previous_snapshot(api, library, tmp_path):
    imported = library.import_json(save(tmp_path / "old.json", article("1")))
    api.ids = ["1"]
    fresh = sync(advanced_search="A", refresh=True)
    assert fresh["fetched_count"] == 1 and fresh["inserted_count"] == 0
    assert next(library.records(imported["run_id"]))["title"] == "Editorial"
    current = next(library.records())
    assert current["title"] == "Paper 1"
    assert current["author_names"] == [["van Dijk", "Ana"], ["Study Group", ""]]
    assert "AU  - van Dijk, Ana" in citations.ris(current)
    assert "SP  - 21\nEP  - 29" in citations.ris(current)
    assert "van Dijk, Ana and {Study Group}" in citations.bibtex(current)


def test_legacy_import_doi_normalization_conflicts_and_reopen(library, tmp_path):
    path = save(
        tmp_path / "old.json",
        article("", "https://doi.org/10.1234/ABC"),
        article("42", "doi: 10.1234/abc"),
        article("42", "", abstract="expanded"),
        article("43", "10.1234/abc"),
        article("44"),
        article_count=5,
        total_hits=10,
        truncated=True,
    )
    result = library.import_json(path)
    assert result["truncated"]
    assert result["article_count"] == result["new_count"] == 3
    assert result["duplicate_count"] == 2 and result["doi_conflicts"] == 1
    rows = list(Library(library.path).records())
    assert [r["pmid"] for r in rows] == ["42", "43", "44"]
    assert rows[0]["doi"] == "10.1234/abc" and rows[0]["abstract"] == "expanded"
    with pytest.raises(ValueError, match="Ambiguous"):
        library.import_json(save(path, article("45"), article("", "10.1234/abc")))
    assert library.history()["library_count"] == 3
    assert library.history()["run_count"] == 1


def test_concurrent_imports_keep_one_identity(library, tmp_path):
    path = save(tmp_path / "old.json", article("1"), article("1"), article("", "10.1234/abc"))
    with ThreadPoolExecutor(max_workers=3) as pool:
        stats = list(pool.map(library.import_json, [path] * 3))
    assert sorted(r["inserted_count"] for r in stats) == [0, 0, 2]
    assert library.history()["library_count"] == 2
    assert library.history()["run_count"] == 3


@pytest.mark.parametrize(
    "bad",
    [
        article(""),
        article("abc"),
        article("", "bad-doi"),
        article("2", authors="x"),
        article("2", keywords=[{}]),
    ],
)
def test_invalid_import_rolls_back(bad, library, tmp_path):
    with pytest.raises(ValueError):
        library.import_json(save(tmp_path / "bad.json", article("1"), bad))
    assert library.history()["library_count"] == library.history()["run_count"] == 0


def test_invalid_tool_inputs(api, tmp_path):
    assert not sync(advanced_search="A", repeat_run_id=1)["success"]
    assert not sync(repeat_run_id=999)["success"]
    assert not sync(advanced_search=" ")["success"]
    api.esearch.assert_not_called()
    for filename in ("../old.json", "old.txt", str(tmp_path / "old.json")):
        assert not asyncio.run(server.import_results(filename))["success"]
    assert not asyncio.run(server.list_articles(new_only=True))["success"]
    assert not asyncio.run(server.library_history(limit=0))["success"]
    assert not asyncio.run(server.export_library("pdf"))["success"]
    assert not asyncio.run(server.export_library("json", run_id=999))["success"]
    assert not [p for p in tmp_path.iterdir() if p.is_file()]


def test_json_analysis_and_repeat_import(api, tmp_path):
    save(tmp_path / "old.json", article("100", publication_date="2025 Feb", keywords=["AI"]))
    run = asyncio.run(server.import_results("old.json"))
    duplicate = asyncio.run(server.import_results("old.json"))
    assert run["new_count"] == 1 and duplicate["new_count"] == 0
    empty = asyncio.run(server.export_library("bibtex", duplicate["run_id"], True))
    assert empty["article_count"] == 0 and empty["filename"] is None
    first = asyncio.run(server.export_library("json", run["run_id"], True))
    second = asyncio.run(server.export_library("json"))
    assert first["filename"] != second["filename"]
    report = PubMedAnalyzer().generate_comprehensive_analysis(str(tmp_path / first["filename"]))
    assert report["publication_counts"]["counts"] == [1]
    assert report["keyword_analysis"]["trends"]["months"] == ["2025-02"]
    assert asyncio.run(server.list_articles(limit=1, offset=1))["articles"] == []


def test_late_identifier_pair_links_without_rewriting_history(library, tmp_path):
    path = tmp_path / "source.json"
    original = library.import_json(
        save(path, article("91"), article("", "10.1000/abc", abstract="AI"))
    )
    linked = library.import_json(save(path, article("91", "10.1000/abc")))
    assert linked["linked_count"] == 1 and linked["new_count"] == 0
    assert library.history()["library_count"] == 1
    assert len(list(library.records(original["run_id"]))) == 2
    assert list(library.records()) == [article("91", "10.1000/abc", abstract="AI")]
    assert not library.import_json(save(path, article("", "10.1000/ABC")))["inserted_count"]


def test_linked_identifiers_in_same_file(library, tmp_path):
    result = library.import_json(
        save(
            tmp_path / "a.json",
            article("99"),
            article("", "10.1000/test"),
            article("99", "10.1000/test"),
        )
    )
    assert result["inserted_count"] == result["article_count"] == result["new_count"] == 1
    assert result["duplicate_count"] == 2


def test_truncated_import_preserves_coverage_and_provenance(library, tmp_path):
    original = library.import_json(
        save(tmp_path / "limited.json", article("5"), total_hits=1200, truncated=True)
    )
    out = citations.export(library, tmp_path, "json", original["run_id"])
    path = tmp_path / out["filename"]
    info = json.loads(path.read_text(encoding="utf-8"))["metadata"]
    assert info["total_hits"] == 1200 and info["truncated"]
    assert info["source_run"] == original
    assert library.import_json(path)["truncated"]


def test_invalid_list_length(api, tmp_path):
    api.esearch.side_effect = None
    api.esearch.return_value.data = {"Count": "2", "IdList": ["1"]}
    with pytest.raises(SearchError):
        PubMedSearcher(results_dir=tmp_path).search_ids("A", 10)
