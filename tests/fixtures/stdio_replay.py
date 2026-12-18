"""Test-only stdio server. Replace Entrez transport, never production tool handlers."""

import io
import json
from pathlib import Path

from Bio import Entrez

from pubmearch import pubmed_searcher, server

HERE = Path(__file__).parent
IDS = list(json.loads((HERE / "expected.json").read_text(encoding="utf-8")))
read_xml = Entrez.read


class SearchResponse(io.BytesIO):
    def __init__(self, ids):
        super().__init__()
        self.result = {"IdList": ids, "Count": str(len(ids)), "WebEnv": "test", "QueryKey": "1"}


def search(term, **kwargs):
    if term == "network-failure":
        raise OSError("simulated ESearch outage")
    return SearchResponse([] if term == "empty" else IDS)


def fetch(**kwargs):
    return (HERE / "pubmed.xml").open("rb")


def read(handle):
    if isinstance(handle, SearchResponse):
        return handle.result
    return read_xml(handle)


def offline(*args, **kwargs):
    raise RuntimeError("Unexpected network request during fixture replay")


if __name__ == "__main__":
    from Bio.Entrez import Parser

    Parser.urlopen = offline
    pubmed_searcher.require_network = lambda stage: None
    Entrez.esearch = search
    Entrez.efetch = fetch
    Entrez.read = read
    server.main()
