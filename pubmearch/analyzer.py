#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
PubMed Analysis Module

This module provides analysis functionality for PubMed search results, 
including research hotspots, trends, and publication statistics.
"""

import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, List, Tuple

_MONTHS = {name: index for index, name in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".lower().split(), 1
)}


def _parse_date(value: str) -> datetime | int | None:
    """Return a date, a year for imprecise records, or None for invalid dates."""
    fields = (value or "").split()
    if not fields or not re.fullmatch(r"[0-9]{4}", fields[0]):
        return None
    year = int(fields[0])
    if year == 0:
        return None
    if len(fields) == 1:
        return year
    if len(fields) == 2 and "-" in fields[1]:
        months = fields[1].lower().split("-")
        if len(months) == 2 and all(m in _MONTHS for m in months) and _MONTHS[months[0]] <= _MONTHS[months[1]]:
            return year
        return None
    if len(fields) > 3:
        return None
    month = fields[1]
    try:
        number = int(month) if month.isdigit() else _MONTHS[month.lower()]
        return datetime(year, number, int(fields[2]) if len(fields) == 3 else 1)
    except (KeyError, ValueError, OverflowError):
        return None


class PubMedAnalyzer:
    """Class to analyze PubMed search results from text files."""
    
    def __init__(self, results_dir: str = "../results"):
        """
        Initialize the PubMed analyzer.
        
        Args:
            results_dir: Directory containing PubMed search result text files
        """
        self.results_dir = results_dir
        
    def parse_results_file(self, filepath: str) -> List[Dict[str, Any]]:
        """
        Parse a PubMed results file (txt or json) into structured data.
        
        Args:
            filepath: Path to the results file
            
        Returns:
            List of dictionaries containing structured article data
        """
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"File not found: {filepath}")
        
        # Choose parsing method based on file extension
        if filepath.endswith('.json'):
            return self._parse_json_file(filepath)
        else:
            return self._parse_txt_file(filepath)

    def _parse_json_file(self, filepath: str) -> List[Dict[str, Any]]:
        """Parse a JSON results file."""
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data.get("articles", [])

    def _parse_txt_file(self, filepath: str) -> List[Dict[str, Any]]:
        """Parse a text results file."""
        articles = []
        current_article = None
        section = None
        
        with open(filepath, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            
            i = 0
            while i < len(lines):
                line = lines[i].strip()
                
                # New article marker
                if line.startswith("Article ") and i + 1 < len(lines) and "-" * 10 in lines[i+1]:
                    if current_article:
                        articles.append(current_article)
                    current_article = {
                        "title": "",
                        "authors": [],
                        "journal": "",
                        "publication_date": "",
                        "abstract": "",
                        "keywords": [],
                        "pmid": "",
                        "doi": ""
                    }
                    section = None
                    i += 1  # The loop increment also advances one line.
                
                # Section headers
                elif line.startswith("Title: "):
                    current_article["title"] = line[7:].strip()
                    section = "title"
                elif line.startswith("Authors: "):
                    authors_line = line[9:].strip()
                    if authors_line != "N/A":
                        current_article["authors"] = [a.strip() for a in authors_line.split(",")]
                    section = None
                elif line.startswith("Journal: "):
                    current_article["journal"] = line[9:].strip()
                    section = None
                elif line.startswith("Publication Date: "):
                    current_article["publication_date"] = line[18:].strip()
                    section = None
                elif line == "Abstract:":
                    section = "abstract"
                elif line.startswith("Keywords: "):
                    keywords_line = line[10:].strip()
                    current_article["keywords"] = [k.strip() for k in keywords_line.split(",")]
                    section = None
                elif line.startswith("PMID: "):
                    current_article["pmid"] = line[6:].strip()
                    section = None
                elif line.startswith("DOI: "):
                    current_article["doi"] = line[5:].strip()
                    section = None
                elif line.startswith("=" * 20):
                    section = None
                
                # Content sections
                elif section == "abstract" and line and not line.startswith("Keywords: "):
                    current_article["abstract"] += line + " "
                
                i += 1
            
            # Add the last article
            if current_article:
                articles.append(current_article)
        
        return articles

    def extract_publication_dates(self, articles: List[Dict[str, Any]]) -> List[Tuple[str, datetime]]:
        """Keep the existing interface for articles with month-level precision."""
        return [
            (article.get("title", ""), date)
            for article in articles
            if isinstance(date := _parse_date(article.get("publication_date")), datetime)
        ]

    def analyze_research_keywords(self, articles: List[Dict[str, Any]], top_n: int = 20,
                                  include_trends: bool = True) -> Dict[str, Any]:
        """Count keyword occurrences and date each article independently."""
        if top_n < 1:
            raise ValueError("top_n must be positive")
        counts = Counter(kw for article in articles for kw in article.get("keywords", []))
        top = dict(counts.most_common(top_n))
        keyword_articles = defaultdict(list)
        monthly = defaultdict(Counter)
        excluded = 0
        fields = ("title", "authors", "journal", "publication_date", "pmid", "doi")
        for article in articles:
            keywords = [kw for kw in article.get("keywords", []) if kw in top]
            for kw in keywords:
                keyword_articles[kw].append({
                    key: article.get(key, [] if key == "authors" else "") for key in fields
                })
            if include_trends:
                date = _parse_date(article.get("publication_date"))
                if isinstance(date, datetime):
                    monthly[date.strftime("%Y-%m")].update(keywords)
                else:
                    excluded += 1

        results = {
            "top_keywords": [{"keyword": kw, "count": count} for kw, count in top.items()],
            "keyword_articles": dict(keyword_articles),
        }
        if include_trends:
            months = sorted(monthly)
            results["trends"] = {
                "months": months,
                "keywords": list(top),
                "counts": [
                    {"keyword": kw, "monthly_counts": [monthly[m][kw] for m in months]}
                    for kw in top
                ],
                "excluded_date_count": excluded,
            }
        return results

    def analyze_publication_count(self, articles: List[Dict[str, Any]],
                                  months_per_period: int = 3) -> Dict[str, Any]:
        """Group by calendar periods, excluding dates coarser than the report."""
        if not 1 <= months_per_period <= 12:
            raise ValueError("months_per_period must be between 1 and 12")
        counts = Counter()
        for article in articles:
            date = _parse_date(article.get("publication_date"))
            if isinstance(date, datetime):
                counts[date.year, (date.month - 1) // months_per_period + 1] += 1
            elif isinstance(date, int) and months_per_period == 12:
                counts[date, 1] += 1

        periods = sorted(counts)
        total = sum(counts.values())
        return {
            "periods": [f"{year}-P{period}" for year, period in periods],
            "counts": [counts[key] for key in periods],
            "months_per_period": months_per_period,
            "total_publications": total,
            "excluded_date_count": len(articles) - total,
        }

    def generate_comprehensive_analysis(self, filepath: str, top_keywords: int = 20,
                                     months_per_period: int = 3) -> Dict[str, Any]:
        """
        Generate a comprehensive analysis of PubMed results from a file.
        
        Args:
            filepath: Path to the results text file
            top_keywords: Number of top keywords for hotspot analysis
            months_per_period: Number of months per period for publication count
            
        Returns:
            Dictionary with comprehensive analysis results
        """
        try:
            articles = self.parse_results_file(filepath)
            
            if not articles:
                return {"error": "No articles found in the file."}
            
            # Generate analysis components
            keyword_analysis = self.analyze_research_keywords(articles, top_keywords)
            pub_counts = self.analyze_publication_count(articles, months_per_period)
            
            # Combine results
            results = {
                "file_analyzed": os.path.basename(filepath),
                "analysis_timestamp": datetime.now().isoformat(),
                "article_count": len(articles),
                "keyword_analysis": keyword_analysis,
                "publication_counts": pub_counts
            }
            
            return results
            
        except Exception as e:
            return {"error": str(e)}
    
    def list_result_files(self) -> List[str]:
        """
        List all result files in the results directory.
        
        Returns:
            List of filenames
        """
        if not os.path.exists(self.results_dir):
            return []
        
        return [f for f in os.listdir(self.results_dir) if f.endswith('.txt')]
