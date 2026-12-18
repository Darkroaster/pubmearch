"""Safe failures for PubMed requests. Never include a request URL or response body."""

import os
import socket
import ssl
from urllib.error import HTTPError, URLError


class SearchError(RuntimeError):
    """An upstream failure or incomplete result set, never an empty search."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code

    def as_failure(self) -> dict:
        result = {"success": False, "error": str(self)}
        if self.code:
            result["error_code"] = self.code
        return result


def require_network(stage: str) -> None:
    """Avoid Entrez's network retries when the host explicitly disables networking."""
    if os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1":
        raise SearchError(
            f"{stage}: network access is disabled in this process. Use a network-enabled "
            "MCP host or export citations in a browser via PubMed > Send to > Citation "
            "Manager. Save the .nbib file in the results directory and call import_results "
            "with the filename. An import does not sync a query.",
            "network_disabled",
        )


def request_error(stage: str, exc: Exception) -> SearchError:
    """Classify common urllib/Biopython errors without echoing untrusted messages."""
    if isinstance(exc, HTTPError):
        if exc.code == 429:
            return SearchError(f"{stage}: HTTP 429, rate limit reached. Retry later.", "rate_limited")
        if exc.code == 407:
            return SearchError(f"{stage}: HTTP 407, check proxy authentication.", "proxy_auth")
        if 500 <= exc.code < 600:
            return SearchError(f"{stage}: HTTP {exc.code}, retry later.", "upstream_unavailable")
        return SearchError(f"{stage}: HTTP {exc.code}, check the request and access.", "http_error")

    cause = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(cause, socket.gaierror):
        return SearchError(
            f"{stage}: DNS resolution failed. Check network access, DNS and proxy settings "
            "on the MCP host. For offline use, import a PubMed .nbib export.",
            "dns_error",
        )
    if isinstance(cause, ssl.SSLError):
        return SearchError(f"{stage}: TLS failure. Check the host's certificate trust.", "tls_error")
    if isinstance(cause, TimeoutError):
        return SearchError(f"{stage}: request timed out. Retry later.", "timeout")
    if isinstance(cause, PermissionError):
        return SearchError(f"{stage}: connection denied. Check host permissions.", "access_denied")
    if isinstance(exc, (URLError, ConnectionError)) or isinstance(cause, OSError):
        return SearchError(f"{stage}: connection failed. Check network and proxy.", "network_error")
    return SearchError(
        f"{stage}: PubMed request or response processing failed.", "pubmed_error"
    )
