# PubMed citation fixtures

The six metadata records in [pubmed.xml](pubmed.xml) came from NCBI PubMed EFetch on 2026-12-18. [expected.json](expected.json) was transcribed from selected XML fields separately from Pubmearch's parser. It represents the retained metadata at capture time. Never use this reduced sample for an analysis of the underlying publications.

| PMID | Issue date in sample | Test purpose |
| --- | --- | --- |
| [1](https://pubmed.ncbi.nlm.nih.gov/1/) | 1975 Jun | Short PMID and abbreviated pages |
| [19304878](https://pubmed.ncbi.nlm.nih.gov/19304878/) | 2009 Jun 01 | Day precision and a MeSH descriptor containing a comma |
| [31452104](https://pubmed.ncbi.nlm.nih.gov/31452104/) | 2019 | Year only, compound surname, author keywords and MeSH |
| [33849035](https://pubmed.ncbi.nlm.nih.gov/33849035/) | 2021 | Year only, collective author |
| [26000488](https://pubmed.ncbi.nlm.nih.gov/26000488/) | 2015 May 21 | Full date and page range |
| [17943180](https://pubmed.ncbi.nlm.nih.gov/17943180/) | 2008 Apr | Month precision and journal issue |

## Scope and provenance

- [Capture run](https://github.com/Darkroaster/pubmearch/actions/runs/50228418254) used EFetch with the six listed PMIDs and XML output. SHA-256 of the original response before reduction was `267e4c7bec36f7e94b0ca01cb09f2e605ea08d86023af1bf95a72f3c651ad9d2`. The complete response was not committed.
- Retained citation identifiers, journal information, titles, pagination, the first two author positions and any collective authors, the first three MeSH headings and author keywords. Abstracts and affiliations are omitted. The capture script replaces the DTD reference with `pubmed_190101.dtd`, which Biopython bundles for offline use. The sample is a projection of real XML and omits elements required by the complete NLM DTD.
- Six annual records are expected. Four have a month, and two are excluded from monthly trends. Among retained descriptors, `Animals` occurs in records 1, 17943180 and 26000488.
- [stdio_replay.py](stdio_replay.py) stubs ESearch responses and serves the sample to EFetch. It is a test executable outside the installed package. The live tests use a separate, unmodified server and compare stable identifiers, not the reduced author or keyword lists.

## Refreshing the sample

Set `NCBI_USER_EMAIL` to a contact address. From the repository root, run the following Python command to create a UTF-8 candidate beside the original fixture.

```bash
python -c "import subprocess,sys,pathlib; pathlib.Path('candidate.xml').write_bytes(subprocess.check_output([sys.executable,'-X','utf8','tests/fixtures/capture_pubmed.py']))"
```

Compare the candidate with the retained XML and the PubMed pages, review any changes to the expected values independently, then update provenance and run `python -m pytest -q`. PubMed records can be revised over time.
