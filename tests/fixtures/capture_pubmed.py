"""Capture a small metadata-only PubMed fixture. Run manually, never during tests."""

import os
import sys
import xml.etree.ElementTree as ET
from hashlib import sha256
from urllib.parse import urlencode
from urllib.request import urlopen

PMIDS = ["1", "19304878", "31452104", "33849035", "26000488", "17943180"]


def retain(parent, allowed):
    for child in list(parent):
        if child.tag not in allowed:
            parent.remove(child)


def capture():
    query = urlencode(
        dict(
            db="pubmed",
            id=",".join(PMIDS),
            retmode="xml",
            tool="pubmearch",
            email=os.environ["NCBI_USER_EMAIL"],
        )
    )
    with urlopen(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?" + query, timeout=45
    ) as response:
        raw = response.read()
    print("Source SHA256", sha256(raw).hexdigest(), file=sys.stderr)
    root = ET.fromstring(raw)
    assert sorted(x.text for x in root.findall("./PubmedArticle/MedlineCitation/PMID")) == sorted(
        PMIDS
    )
    for article in root:
        citation = article.find("MedlineCitation")
        retain(citation, {"PMID", "Article", "MeshHeadingList", "KeywordList"})
        details = citation.find("Article")
        retain(details, {"Journal", "ArticleTitle", "Pagination", "AuthorList"})
        authors = details.find("AuthorList")
        if authors is not None:
            for index, author in enumerate(list(authors)):
                if index >= 2 and author.find("CollectiveName") is None:
                    authors.remove(author)
                else:
                    retain(author, {"LastName", "ForeName", "Initials", "CollectiveName"})
        mesh = citation.find("MeshHeadingList")
        if mesh is not None:
            del mesh[3:]
        retain(article.find("PubmedData"), {"ArticleIdList"})
    ET.indent(root)
    print('<?xml version="1.0" encoding="UTF-8"?>')
    print(
        '<!DOCTYPE PubmedArticleSet SYSTEM "https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_190101.dtd">'
    )
    print(ET.tostring(root, encoding="unicode"))


if __name__ == "__main__":
    capture()
