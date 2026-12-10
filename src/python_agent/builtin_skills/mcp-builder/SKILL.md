---
name: mcp-builder
description: Use when the user wants to try a local Model Context Protocol tool in pyagent, verify a docs_local connection, or understand how tool discovery and calls work.
---

# Try local MCP in pyagent

Use the `docs_local` service for a complete local connection and tool round trip. It requires the project's optional `mcp` dependency and a workspace Markdown folder that the user permits the model to read.

1. Choose a workspace-relative directory. For a smoke check, use a temporary workspace with a small Markdown file containing a unique sentence.
2. If the tools are missing from the current session, have the user enter `/mcp connect docs_local` for `docs/`, or `/mcp connect docs_local "Project Docs"` for a different directory, in the interactive pyagent prompt. Check `/mcp list` for the active connection and its tool names.
3. Call `mcp__docs_local__list_docs` to confirm the expected relative Markdown path appears. Call `mcp__docs_local__search_docs` with the known phrase and confirm the returned path, line number, and excerpt.
4. Disconnect with `/mcp disconnect docs_local` when the session no longer needs the connection. Record which tools and expected results were confirmed. If the optional dependency is missing, report it and use the project's installation instructions.

From a source checkout, `python -m examples.mcp_local` runs the real local service against temporary documents with a simulated model. Look for both tools and a match in `setup.md` to confirm that it ran. For a new service, use the repo's `docs_local` implementation as a reference and test the server with a compatible local client. The interactive `/mcp connect` command selects services registered by pyagent.
