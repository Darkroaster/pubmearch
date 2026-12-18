#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
PubMed Searcher Module

This module provides functionality for searching PubMed and retrieving article data.
"""

import json
import logging
import os
import re
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from Bio import Entrez

logger = logging.getLogger(__name__)


class SearchError(RuntimeError):
    """An upstream failure or incomplete result set, never an empty search."""


def result_stem(name: str | None = None) -> str:
    """Create one unique stem per retrieval for both JSON and TXT exports."""
    if name and any(ch in name for ch in "/\\:"):
        raise ValueError("output_filename must be a file name without directories")
    prefix = Path(name).stem if name else "pubmed_results"
    return f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex}"


def build_query(query: str, date_range: tuple[str | None, str | None] | None) -> str:
    query = query.strip()
    if not query:
        raise ValueError("advanced_search cannot be empty")
    start, end = date_range or (None, None)
    if start is None and end is None:
        return query
    for value in (start, end):
        if value is not None:
            if not re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", value):
                raise ValueError("Dates must use YYYY/MM/DD")
            datetime.strptime(value, "%Y/%m/%d")
    lower, upper = start or "1000/01/01", end or "3000/12/31"
    if lower > upper:
        raise ValueError("start_date must not be later than end_date")
    return f"({query}) AND ({lower}[PDAT] : {upper}[PDAT])"


class PubMedSearcher:
    """Search PubMed using a single ESearch history for all batches."""

    def __init__(self, email: str | None = None, results_dir: str | Path | None = None,
                 api_key: str | None = None):
        self.email = email or os.getenv("NCBI_USER_EMAIL")
        self.api_key = api_key if api_key is not None else os.getenv("NCBI_USER_API_KEY")
        if not self.email:
            raise ValueError("Set NCBI_USER_EMAIL or supply an email address")
        self.results_dir = Path(results_dir) if results_dir else Path(__file__).parent / "results"
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.total_hits = 0

    @property
    def _options(self) -> dict:
        options = {"db": "pubmed", "email": self.email, "tool": "pubmearch"}
        if self.api_key:
            options["api_key"] = self.api_key
        return options

    def search_ids(self, term: str, max_results: int) -> list[str]:
        """Require a complete PMID set before computing a library delta."""
        if not 1 <= max_results <= 10_000:
            raise ValueError("max_results must be between 1 and 10000")
        try:
            with closing(Entrez.esearch(**self._options, term=term, retmax=max_results)) as handle:
                result = Entrez.read(handle)
            count = int(result["Count"])
            ids = list(map(str, result["IdList"]))
        except Exception as exc:
            raise SearchError("PubMed ESearch failed. Check the query and connection.") from exc
        if count > max_results:
            raise SearchError(
                f"{count} hits exceed max_results={max_results}. Narrow the query or "
                "split the date range. No partial sync was saved."
            )
        if len(ids) != count or len(set(ids)) != count or any(
            not re.fullmatch(r"[1-9][0-9]*", pmid) for pmid in ids
        ):
            raise SearchError("ESearch returned an incomplete or invalid PMID list.")
        return ids

    def fetch_ids(self, ids: list[str]) -> list[dict]:
        """Fetch only selected records. Verify identity even if NCBI reorders a batch."""
        articles = []
        for start in range(0, len(ids), 100):
            batch = ids[start:start + 100]
            end = start + len(batch)
            message = f"PubMed EFetch records {start + 1}-{end} of {len(ids)}"
            try:
                with closing(Entrez.efetch(**self._options, id=batch, retmode="xml")) as handle:
                    records = Entrez.read(handle)["PubmedArticle"]
                rows = [self._parse_pubmed_record(r) for r in records]
            except Exception as exc:
                raise SearchError(f"{message}: download or parsing failed.") from exc
            by_id = {row["pmid"]: row for row in rows}
            if len(rows) != len(batch) or set(by_id) != set(batch):
                raise SearchError(f"{message}: received PMIDs do not match requested PMIDs.")
            articles.extend(by_id[pmid] for pmid in batch)
        return articles

    def search(self, advanced_search: str,
               date_range: tuple[str | None, str | None] | None = None,
               max_results: int = 1000) -> List[Dict[str, Any]]:
        """Return all requested articles or raise, never a silently partial batch."""
        self.total_hits = 0
        if not 1 <= max_results <= 10_000:
            raise ValueError("max_results must be between 1 and 10000")
        term = build_query(advanced_search, date_range)
        # Pass identity per request rather than changing process-wide Entrez settings.
        options = self._options
        try:
            with closing(Entrez.esearch(**options, term=term, retmax=0, usehistory="y")) as handle:
                result = Entrez.read(handle)
            self.total_hits = int(result["Count"])
            if self.total_hits == 0:
                return []
            history = {"WebEnv": result["WebEnv"], "query_key": result["QueryKey"]}
        except Exception as exc:
            raise SearchError("PubMed ESearch failed. Check the query and connection.") from exc

        target = min(self.total_hits, max_results)
        articles = []
        seen = set()
        for start in range(0, target, 100):
            size = min(100, target - start)
            message = f"PubMed EFetch records {start + 1}-{start + size} of {target}"
            try:
                with closing(Entrez.efetch(
                    **options, **history, retstart=start, retmax=size, retmode="xml"
                )) as handle:
                    records = Entrez.read(handle)["PubmedArticle"]
                if len(records) != size:
                    raise SearchError(f"{message}: expected {size} articles, received {len(records)}.")
                for record in records:
                    article = self._parse_pubmed_record(record)
                    pmid = article["pmid"]
                    if not pmid or pmid in seen:
                        raise SearchError(f"{message}: missing or duplicate PMID.")
                    seen.add(pmid)
                    articles.append(article)
            except SearchError:
                raise
            except Exception as exc:
                raise SearchError(f"{message}: download or parsing failed.") from exc
        return articles

    def _parse_pubmed_record(self, record: Dict) -> Dict[str, Any]:
        """
        Parse a PubMed record into a structured article dictionary.
        
        Args:
            record: PubMed record from Entrez.read
            
        Returns:
            Dictionary containing structured article data
        """
        article_data = {}
        
        # Get MedlineCitation and Article
        medline_citation = record.get("MedlineCitation", {})
        article = medline_citation.get("Article", {})
        
        # Extract basic article information
        article_data["title"] = article.get("ArticleTitle", "")
        
        # Extract authors
        authors = []
        author_list = article.get("AuthorList", [])
        for author in author_list:
            if "LastName" in author and "ForeName" in author:
                authors.append(f"{author['LastName']} {author['ForeName']}")
            elif "LastName" in author and "Initials" in author:
                authors.append(f"{author['LastName']} {author['Initials']}")
            elif "LastName" in author:
                authors.append(author["LastName"])
            elif "CollectiveName" in author:
                authors.append(author["CollectiveName"])
        article_data["authors"] = authors
        # Preserve structured names for citation export without changing the display list.
        article_data["author_names"] = [
            [str(a["LastName"]), str(a.get("ForeName") or a.get("Initials") or "")]
            if "LastName" in a else [str(a["CollectiveName"]), ""]
            for a in author_list if "LastName" in a or "CollectiveName" in a
        ]
        
        # Extract journal information
        journal = article.get("Journal", {})
        article_data["journal"] = journal.get("Title", "")
        
        # Extract publication date
        pub_date = {}
        journal_issue = journal.get("JournalIssue", {})
        article_data["volume"] = journal_issue.get("Volume", "")
        article_data["issue"] = journal_issue.get("Issue", "")
        article_data["pages"] = article.get("Pagination", {}).get("MedlinePgn", "")
        if "PubDate" in journal_issue:
            pub_date = journal_issue["PubDate"]
        
        pub_date_str = pub_date.get("MedlineDate", "")
        if "Year" in pub_date:
            pub_date_str = pub_date["Year"]
            if "Month" in pub_date:
                pub_date_str += f" {pub_date['Month']}"
                if "Day" in pub_date:
                    pub_date_str += f" {pub_date['Day']}"
                    
        article_data["publication_date"] = pub_date_str
        
        # Extract abstract
        abstract_text = ""
        if "Abstract" in article and "AbstractText" in article["Abstract"]:
            # Handle different abstract formats
            abstract_parts = article["Abstract"]["AbstractText"]
            if isinstance(abstract_parts, list):
                for part in abstract_parts:
                    if isinstance(part, str):
                        abstract_text += part + " "
                    elif isinstance(part, dict) and "#text" in part:
                        label = part.get("Label", "")
                        text = part["#text"]
                        if label:
                            abstract_text += f"{label}: {text} "
                        else:
                            abstract_text += text + " "
            else:
                abstract_text = str(abstract_parts)
        
        article_data["abstract"] = abstract_text.strip()
        
        # Extract keywords
        keywords = []
        # MeSH headings
        mesh_headings = medline_citation.get("MeshHeadingList", [])
        for heading in mesh_headings:
            if "DescriptorName" in heading:
                descriptor = heading["DescriptorName"]
                if isinstance(descriptor, dict) and "content" in descriptor:
                    keywords.append(descriptor["content"])
                elif isinstance(descriptor, str):
                    keywords.append(descriptor)
        
        # Keywords from KeywordList
        keyword_lists = medline_citation.get("KeywordList", [])
        for keyword_list in keyword_lists:
            if isinstance(keyword_list, list):
                for keyword in keyword_list:
                    if isinstance(keyword, str):
                        keywords.append(keyword)
                    elif isinstance(keyword, dict) and "content" in keyword:
                        keywords.append(keyword["content"])
        
        article_data["keywords"] = keywords
        
        # Extract PMID
        pmid = medline_citation.get("PMID", "")
        if isinstance(pmid, dict) and "content" in pmid:
            article_data["pmid"] = pmid["content"]
        else:
            article_data["pmid"] = str(pmid)
        
        article_data["doi"] = ""
        for item in (record.get("PubmedData") or {}).get("ArticleIdList", []):
            if getattr(item, "attributes", {}).get("IdType") == "doi":
                article_data["doi"] = str(item).strip()
            elif isinstance(item, dict) and item.get("IdType") == "doi":
                article_data["doi"] = (item.get("content") or item.get("#text") or "").strip()
            if article_data["doi"]:
                break
        return article_data

    def export_to_txt(self, articles: List[Dict[str, Any]], filename: Optional[str] = None) -> str:
        """
        Export articles to a formatted text file.
        
        Args:
            articles: List of article dictionaries
            filename: Optional output filename
            
        Returns:
            Path to the created file
        """
        if not filename:
            filename = f"{result_stem()}.txt"
        
        filepath = os.path.join(self.results_dir, filename)
        
        with open(filepath, 'x', encoding='utf-8') as f:
            for i, article in enumerate(articles, 1):
                f.write(f"Article {i}\n")
                f.write("-" * 80 + "\n")
                f.write(f"Title: {article.get('title', '')}\n")
                f.write(f"Authors: {', '.join(article.get('authors', []))}\n")
                f.write(f"Journal: {article.get('journal', '')}\n")
                f.write(f"Publication Date: {article.get('publication_date', '')}\n")
                f.write(f"Abstract:\n{article.get('abstract', '')}\n")
                f.write(f"Keywords: {', '.join(article.get('keywords', []))}\n")
                f.write(f"PMID: {article.get('pmid', '')}\n")
                f.write(f"DOI: https://doi.org/{article.get('doi', '')}\n")
                f.write("=" * 80 + "\n\n")
        
        logger.info(f"Exported {len(articles)} articles to {filepath}")
        return filepath
    
    def export_to_json(self, articles: List[Dict[str, Any]], filename: Optional[str] = None,
                       *, total_hits: int | None = None) -> str:
        """
        Export articles to JSON format file.
        
        Args:
            articles: List of article dictionaries
            filename: Optional output filename
            
        Returns:
            Path to the created file
        """
        if not filename:
            filename = f"{result_stem()}.json"
        
        filepath = os.path.join(self.results_dir, filename)
        
        with open(filepath, 'x', encoding='utf-8') as f:
            json.dump({
                "metadata": {
                    "export_time": datetime.now().isoformat(),
                    "article_count": len(articles),
                    **({"total_hits": total_hits, "truncated": total_hits > len(articles)}
                       if total_hits is not None else {}),
                },
                "articles": articles
            }, f, ensure_ascii=False, indent=2)
        
        logger.info(f"Exported {len(articles)} articles to {filepath}")
        return filepath
