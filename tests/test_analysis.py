import pytest

from pubmearch.analyzer import PubMedAnalyzer


def article(date, pmid="1", keyword="AI"):
    return {"title": "Editorial", "pmid": pmid, "publication_date": date, "keywords": [keyword]}


def test_same_title_different_dates():
    rows = [article("2025 Feb", "1"), article("2025 Oct 12", "2")]
    trends = PubMedAnalyzer().analyze_research_keywords(rows)["trends"]
    assert trends["months"] == ["2025-02", "2025-10"]
    assert trends["counts"][0]["monthly_counts"] == [1, 1]


def test_periods_sorted_numerically_across_years():
    rows = [article(d) for d in ("2025 Oct", "2025 Feb", "2024 Dec", "2025 Feb 2")]
    result = PubMedAnalyzer().analyze_publication_count(rows, 1)
    assert result["periods"] == ["2024-P12", "2025-P2", "2025-P10"]
    assert result["counts"] == [1, 2, 1]


def test_year_only_not_assigned_to_january():
    rows = [article(d) for d in ("2025", "2025 Jan", "2025 Apr-May", "", "2025 Feb 30")]
    analyzer = PubMedAnalyzer()
    result = analyzer.analyze_publication_count(rows, 1)
    assert result["counts"] == [1]
    assert result["excluded_date_count"] == 4
    assert result["total_publications"] == sum(result["counts"])
    annual = analyzer.analyze_publication_count(rows, 12)
    assert annual["counts"] == [3]
    assert annual["excluded_date_count"] == 2
    keywords = analyzer.analyze_research_keywords(rows)
    assert keywords["top_keywords"][0]["count"] == 5
    assert keywords["trends"]["counts"][0]["monthly_counts"] == [1]
    assert keywords["trends"]["excluded_date_count"] == 4


def test_numeric_month_and_zero_count_for_observed_month():
    rows = [article("2024 02 29"), article("2024 Mar", "2", "RNA"), article("2024 Apr", "3")]
    trends = PubMedAnalyzer().analyze_research_keywords(rows, top_n=1)["trends"]
    assert trends["months"] == ["2024-02", "2024-03", "2024-04"]
    assert trends["counts"][0]["monthly_counts"] == [1, 0, 1]


@pytest.mark.parametrize("months", [0, -1, 13])
def test_invalid_period(months):
    with pytest.raises(ValueError):
        PubMedAnalyzer().analyze_publication_count([article("2025 Feb")], months)
