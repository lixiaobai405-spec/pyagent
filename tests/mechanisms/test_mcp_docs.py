import json
import os

import pytest

from python_agent.mechanisms.mcp import docs


def test_list_docs_marks_omissions_at_the_character_budget(tmp_path, monkeypatch):
    for name in ("a-" + "文" * 45 + ".md", "b-" + "档" * 45 + ".md"):
        (tmp_path / name).touch()
    monkeypatch.setattr(docs, "MAX_RESULT_CHARS", 100)
    root = tmp_path.resolve()
    result = docs.list_markdown(root)
    assert len(result["files"]) == 1 and result["truncated"]
    assert len(json.dumps(result, ensure_ascii=False)) <= docs.MAX_RESULT_CHARS


def test_list_docs_distinguishes_empty_from_scan_limit(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    assert docs.list_markdown(root) == {"files": [], "truncated": False}
    folder = root / "nested"
    folder.mkdir()
    (folder / "readme.md").touch()
    monkeypatch.setattr(docs, "MAX_DIRECTORIES", 1)
    assert docs.list_markdown(root) == {"files": [], "truncated": True}


def test_docs_scan_skips_hardlinked_markdown(tmp_path):
    root = tmp_path.resolve() / "docs"
    root.mkdir()
    memory = tmp_path / "workspace-memory.md"
    memory.write_text("Private match", encoding="utf-8")
    try:
        os.link(memory, root / "linked.md")
    except OSError:
        pytest.skip("test filesystem does not support hard links")
    (root / "public.md").write_text("Public match", encoding="utf-8")
    assert docs.list_markdown(root) == {"files": ["public.md"], "truncated": False}
    assert docs.search_markdown(root, "match") == {
        "matches": [{"path": "public.md", "line": 1, "snippet": "Public match"}],
    }
