"""Independent docs_local MCP server launched by the host's stdio client."""

from pathlib import Path
import sys
from typing import Annotated

from .docs import list_markdown, search_markdown
from .worker_lifetime import watch_windows_parent


def main():
    watch_windows_parent()
    from mcp.server import MCPServer
    from pydantic import BaseModel, Field

    class SearchMatch(BaseModel):
        path: str
        line: int
        snippet: str

    class SearchResult(BaseModel):
        matches: list[SearchMatch]

    class ListResult(BaseModel):
        files: list[str]
        truncated: bool

    root = Path(sys.argv[1]).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("docs_local requires a documentation directory")
    server = MCPServer("docs_local")

    @server.tool()
    def search_docs(query: Annotated[str, Field(min_length=1, max_length=200)],
                    limit: Annotated[int, Field(ge=1, le=10, strict=True)] = 5) -> SearchResult:
        """Search UTF-8 Markdown in the selected docs folder. Return relative paths, lines and snippets."""
        return SearchResult.model_validate(search_markdown(root, query, limit))

    @server.tool()
    def list_docs() -> ListResult:
        """List Markdown paths relative to the selected docs folder, including subfolders."""
        return ListResult.model_validate(list_markdown(root))

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
