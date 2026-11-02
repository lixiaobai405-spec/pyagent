"""防止拆分后重新依赖旧宿主或动态模块全局注入。"""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / "src" / "python_agent"


def test_modules_have_no_old_runtime_or_dynamic_global_injection():
    for path in ROOT.rglob("*.py"):
        if "builtin_skills" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            assert not isinstance(node, ast.Global), str(path)
            if isinstance(node, ast.ImportFrom):
                assert node.module is None or "python_agent.runtime" not in node.module
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"exec", "eval", "globals"}, str(path)
            if isinstance(node, ast.Attribute):
                assert node.attr != "spec_from_file_location", str(path)
    assert not (ROOT / "runtime" / "harness.py").exists()


def test_core_does_not_import_concrete_mechanisms():
    for path in (ROOT / "core").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert "mechanisms" not in (node.module or ""), str(path)
