"""Network diagnostics and the PubMed Citation manager recovery path."""

import asyncio
import json
import socket
import ssl
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from pubmearch import pubmed_searcher, server
from pubmearch.errors import request_error
from pubmearch.library import Library


@pytest.mark.parametrize(
    "exc, code",
    [
        (URLError(socket.gaierror(11001, "private")), "dns_error"),
        (socket.gaierror(-2, "private"), "dns_error"),
        (URLError(ssl.SSLError("private")), "tls_error"),
        (URLError(TimeoutError("private")), "timeout"),
        (ConnectionRefusedError("private"), "network_error"),
        (URLError(PermissionError("private")), "access_denied"),
        (HTTPError("private", 400, "private", {}, None), "http_error"),
        (HTTPError("private", 407, "private", {}, None), "proxy_auth"),
        (HTTPError("private", 429, "private", {}, None), "rate_limited"),
        (HTTPError("private", 503, "private", {}, None), "upstream_unavailable"),
        (ValueError("private"), "pubmed_error"),
    ],
)
def test_safe_diagnostics(exc, code):
    failure = request_error("ESearch", exc).as_failure()
    assert failure["success"] is False and failure["error_code"] == code
    assert "private" not in json.dumps(failure)


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "results_dir", tmp_path)
    monkeypatch.setenv("PUBMEARCH_DB_PATH", str(tmp_path / "offline.db"))
    monkeypatch.setenv("NCBI_USER_EMAIL", "test@example.org")
    monkeypatch.setenv("CODEX_SANDBOX_NETWORK_DISABLED", "1")
    transport = Mock()
    monkeypatch.setattr(pubmed_searcher, "Entrez", transport)
    yield tmp_path
    assert not transport.mock_calls


@pytest.mark.parametrize("tool", [server.search_pubmed, server.sync_pubmed])
def test_network_disabled_is_not_zero_hits(offline, tool):
    failed = asyncio.run(tool(advanced_search="private"))
    assert failed["error_code"] == "network_disabled" and not failed["success"]
    assert "ESearch" in failed["error"] and "private" not in failed["error"]
    assert "total_hits" not in failed and not list(offline.iterdir())
    invalid = asyncio.run(tool(advanced_search=" ", max_results=1))
    assert "empty" in invalid["error"]


@pytest.mark.parametrize("tool", [server.search_pubmed, server.sync_pubmed])
@pytest.mark.parametrize("stage", ["ESearch", "EFetch"])
def test_wrapped_dns_error_reaches_tool(tmp_path, monkeypatch, tool, stage):
    monkeypatch.setattr(server, "results_dir", tmp_path)
    monkeypatch.setenv("PUBMEARCH_DB_PATH", str(tmp_path / "library.db"))
    monkeypatch.setenv("NCBI_USER_EMAIL", "test@example.org")
    transport = Mock()
    monkeypatch.setattr(pubmed_searcher, "Entrez", transport)
    monkeypatch.setattr(pubmed_searcher, "require_network", lambda stage: None)
    transport.read.return_value = {
        "Count": "1", "IdList": ["1"], "WebEnv": "private", "QueryKey": "1"
    }
    method = transport.esearch if stage == "ESearch" else transport.efetch
    method.side_effect = URLError(socket.gaierror(11001, "private"))
    result = asyncio.run(tool(advanced_search="private"))
    assert result["error_code"] == "dns_error" and stage in result["error"]
    assert not result["success"] and "private" not in json.dumps(result)
    assert not list(tmp_path.glob("*.json")) and not list(tmp_path.glob("*.txt"))
    assert Library(tmp_path / "library.db").history()["run_count"] == 0


NBIB = """PMID- 1234
TI  - A clinical
      agent
FAU - van Dijk, Ana
CN  - Research Group
JT  - Test Journal
DP  - 2026 Dec
DEP - 20261015
LID - 10.1234/Example [doi]
MH  - *Neoplasms/diagnosis
OT  - Médical
AB  - One
      two.
SO  - Test Journal. 2026 Dec.

"""


def test_offline_import_repeat_and_export(offline, monkeypatch):
    monkeypatch.delenv("NCBI_USER_EMAIL")
    path = offline / "study.NBIB"
    path.write_text(NBIB, encoding="utf-8-sig")
    first = asyncio.run(server.import_results(path.name))
    assert first["kind"] == "import" and first["fetched_count"] == 0
    assert first["inserted_count"] == first["article_count"] == 1
    second = asyncio.run(server.import_results(path.name))
    assert second["inserted_count"] == 0
    result = asyncio.run(server.export_library("json", first["run_id"]))
    row = json.loads((offline / result["filename"]).read_text("utf-8"))["articles"][0]
    assert row["title"] == "A clinical agent" and row["abstract"] == "One two."
    assert row["author_names"] == [["van Dijk", "Ana"], ["Research Group", ""]]
    assert row["publication_date"] == "2026 Dec" and row["electronic_date"] == "20261015"
    assert row["doi"] == "10.1234/example" and row["pmid"] == "1234"
    assert row["keywords"] == ["Neoplasms", "Médical"]


@pytest.mark.parametrize("payload", ["", "bad", NBIB + "PMID- 5\nTI  - Truncated\n"])
def test_invalid_nbib_never_partially_imports(offline, payload):
    path = offline / "bad.nbib"
    path.write_text(payload, encoding="utf-8")
    for name in (path.name, "../bad.nbib", str(path)):
        assert not asyncio.run(server.import_results(name))["success"]
    assert Library(offline / "offline.db").history()["run_count"] == 0
