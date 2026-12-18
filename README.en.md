# Pubmearch

Search PubMed in your AI assistant, track a research topic, and export new citations for Zotero.

[简体中文](README.md) · [Tool reference and tests](docs/reference.md) · [MIT](LICENSE)

## Features

- **Search PubMed** by query and publication date. Save results as JSON and TXT.
- **Track a topic** by repeating a search. Export new matches as RIS or BibTeX.
- **Explore trends** in publication counts, MeSH terms and author keywords.

## How it works

Your AI assistant calls Pubmearch over MCP. Pubmearch runs locally and sends searches to NCBI. A one-time search saves files. A sync keeps citations and search history in a local SQLite database.

Each sync checks the full list of matching PMIDs and downloads only missing citations by default. This catches older papers that PubMed indexed recently. Sync runs on request.

## Quick start

You need Python 3.10+ and an MCP client that supports local servers over stdio.

**1. Install Pubmearch**

[Download the latest source archive](https://github.com/Darkroaster/pubmearch/releases/latest), extract it and open a terminal in the directory containing `pyproject.toml`.

Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

**2. Configure your MCP client**

For clients that use `mcpServers`, replace the email with your contact address for NCBI. Use absolute paths to the executable and a writable results directory. On macOS and Linux, the executable is `.venv/bin/pubmearch_mcp` under the project directory.

```json
{
  "mcpServers": {
    "pubmearch": {
      "command": "C:/projects/pubmearch/.venv/Scripts/pubmearch_mcp.exe",
      "env": {
        "NCBI_USER_EMAIL": "you@example.org",
        "PUBMEARCH_RESULTS_DIR": "C:/PubMed/results"
      }
    }
  }
}
```

**3. Verify the connection**

Save the configuration, restart the client and ask your assistant to run this query.

> Use Pubmearch to search for `31452104[PMID]`. Tell me the article title and the names of the saved files.

Expect one match and two new files in the results directory, one JSON and one TXT.

## Customization and troubleshooting

| Goal or symptom | What to do |
| --- | --- |
| Track a topic | Ask to sync papers on single-cell sequencing in prostate cancer published since 2025. Save the `run_id`. Later, repeat that run and export only new matches as RIS. |
| Limit the number of results | Set `max_results`. Above that limit a search saves a subset, while a sync stops before adding any records. |
| Choose a storage location | Set `PUBMEARCH_RESULTS_DIR` in `env`. The database defaults to that directory when set. Use `PUBMEARCH_DB_PATH` to specify a separate database file. |
| Client cannot connect | Check the executable path in `command`. Restart the client and call `list_result_files`. An empty list still confirms the connection. |
| Search fails | Check `NCBI_USER_EMAIL` and the MCP process's network access. For `network_disabled`, [import a PubMed .nbib file offline](docs/reference.md#offline). A successful search with zero matches creates no files. |
| Monthly totals fall short of annual totals | Papers with only a year count toward annual totals. Check `excluded_date_count` for the number omitted from the requested time periods. |
