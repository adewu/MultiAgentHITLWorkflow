"""Web/search tools for agents — fetch URLs, search documentation."""

from __future__ import annotations

import json
from typing import Optional

from langchain_core.tools import tool


@tool
def fetch_url(url: str) -> str:
    """Fetch the content of a URL and return as text.

    Args:
        url: The URL to fetch.
    """
    try:
        import urllib.request
        import urllib.error

        req = urllib.request.Request(url, headers={"User-Agent": "LangGraph-Agent/1.0"})
        with urllib.request.urlopen(req, timeout=15) as response:
            content = response.read().decode("utf-8", errors="replace")
            if len(content) > 20000:
                content = content[:20000] + "\n... [truncated]"
            return content
    except urllib.error.HTTPError as e:
        return f"HTTP Error {e.code}: {e.reason}"
    except Exception as e:
        return f"Error fetching URL: {e}"


@tool
def search_documentation(query: str, source: str = "general") -> str:
    """Search for technical documentation or examples.

    Args:
        query: The search query for documentation.
        source: Documentation source hint (e.g., 'python', 'react', 'mdn').
    """
    search_urls = {
        "python": f"https://docs.python.org/3/search.html?q={query}",
        "mdn": f"https://developer.mozilla.org/en-US/search?q={query}",
        "npm": f"https://www.npmjs.com/search?q={query}",
    }

    hint = search_urls.get(source, f"Search for: {query}")
    return f"Documentation search hint: {hint}\nNote: For accurate results, use fetch_url with a specific documentation page URL."
