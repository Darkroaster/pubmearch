import asyncio
import json
from unittest.mock import Mock

import pytest

from pubmearch import pubmed_searcher, server
from pubmearch.pubmed_searcher import PubMedSearcher


def record(pmid):
    return {
        "MedlineCitation": {
            "PMID": str(pmid),
            "Article": {
                "ArticleTitle": "Editorial",
                "Journal": {"JournalIssue": {"PubDate": {"Year": "2025", "Month": "Feb"}}},
            },
            "KeywordList": [["AI"]],
        }
    }


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("NCBI_USER_EMAIL", "test@example.org")
    monkeypatch.delenv("NCBI_USER_API_KEY", raising=False)
    monkeypatch.setattr(server, "results_dir", tmp_path)
    client = Mock()
    client.esearch.return_value.data = {"Count": "250", "WebEnv": "abc", "QueryKey": "1"}
    client.read.side_effect = lambda handle: handle.data

    def fetch(retstart, retmax, **kwargs):
        rows = [record(i + 1) for i in range(retstart, min(250, retstart + retmax))]
        return Mock(data={"PubmedArticle": rows})

    client.efetch.side_effect = fetch
    monkeypatch.setattr(pubmed_searcher, "Entrez", client)
    monkeypatch.setattr(pubmed_searcher, "require_network", lambda stage: None)
    return client


@pytest.mark.parametrize("limit,expected", [(1, 1), (10, 10), (100, 100), (150, 150), (300, 250)])
def test_limits_and_history(api, tmp_path, limit, expected):
    rows = PubMedSearcher(results_dir=tmp_path).search("test", max_results=limit)
    assert len(rows) == expected
    assert [row["pmid"] for row in rows] == list(map(str, range(1, expected + 1)))
    assert sum(call.kwargs["retmax"] for call in api.efetch.call_args_list) == expected
    assert all(call.kwargs["WebEnv"] == "abc" for call in api.efetch.call_args_list)
    api.esearch.return_value.close.assert_called_once()


def search(**kwargs):
    return asyncio.run(server.search_pubmed("A OR B", **kwargs))


@pytest.mark.parametrize(
    "start,end", [("2024/02/29", None), (None, "2025/12/31"), ("2023/01/01", "2024/02/29")]
)
def test_inclusive_date_filters(api, start, end):
    result = search(start_date=start, end_date=end, max_results=1)
    assert result["success"]
    query = api.esearch.call_args.kwargs["term"]
    assert query.startswith("(A OR B) AND ")
    assert (start or "1000/01/01") in query
    assert (end or "3000/12/31") in query


@pytest.mark.parametrize(
    "bad",
    [
        {"start_date": "2025/02/29"},
        {"end_date": "2024/1/2"},
        {"start_date": "2025/01/02", "end_date": "2025/01/01"},
        {"max_results": 0},
        {"max_results": -1},
        {"max_results": 10001},
    ],
)
def test_invalid_inputs_do_not_contact_pubmed(api, bad):
    assert not search(**bad)["success"]
    api.esearch.assert_not_called()


@pytest.mark.parametrize("name", [None, "study.json"])
def test_unique_pairs_and_metadata(api, tmp_path, name):
    first = search(max_results=1, output_filename=name)
    second = search(max_results=2, output_filename=name)
    assert first["success"] and second["success"]
    assert first["json_file"] != second["json_file"]
    assert len(list(tmp_path.iterdir())) == 4
    for count, response in enumerate((first, second), 1):
        path = tmp_path / response["json_file"]
        assert path.with_suffix(".txt").name == response["txt_file"]
        data = json.loads(path.read_text(encoding="utf-8"))
        assert len(data["articles"]) == response["article_count"] == count
        assert response["total_hits"] == data["metadata"]["total_hits"] == 250
        assert response["truncated"] is True
        for ext in (".txt", ".json"):
            rows = server.analyzer.parse_results_file(str(path.with_suffix(ext)))
            assert rows[0]["title"] == "Editorial"
            assert rows[0]["publication_date"] == "2025 Feb"


@pytest.mark.parametrize("failure", ["network", "short", "duplicate"])
def test_incomplete_batch_fails_without_export(api, tmp_path, failure):
    fetch = api.efetch.side_effect

    def faulty(**kwargs):
        handle = fetch(**kwargs)
        if kwargs["retstart"] == 100:
            if failure == "network":
                raise OSError("unavailable")
            if failure == "short":
                handle.data["PubmedArticle"].pop()
            else:
                handle.data["PubmedArticle"][0] = record(1)
        return handle

    api.efetch.side_effect = faulty
    result = search(max_results=250)
    assert not result["success"]
    assert "101" in result["error"] and "200" in result["error"]
    assert not list(tmp_path.iterdir())


def test_search_error_distinct_from_empty(api):
    api.esearch.return_value.data = {"Count": "0"}
    empty = search()
    api.esearch.side_effect = OSError("network unavailable")
    failed = search()
    assert not failed["success"]
    assert "ESearch" in failed["error"]
    assert empty["success"] and empty["total_hits"] == empty["article_count"] == 0
    assert empty["json_file"] is empty["txt_file"] is None
    assert "error" not in empty
    api.efetch.assert_not_called()


def test_entry_point(monkeypatch):
    run = Mock()
    monkeypatch.setattr(server.pubmearch, "run", run)
    server.main()
    run.assert_called_once()
