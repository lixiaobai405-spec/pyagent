"""Send and resume local attachments through the CLI with simulated SDKs."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from python_agent.cli import main as run_cli
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.attachments import load_clipboard_attachment


def write_example_pdf(path):
    writer = PdfWriter()
    for text in ("page-one-omitted", "page-two-marker"):
        page = writer.add_blank_page(width=250, height=250)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 30 100 Td ({text}) Tj ET".encode("ascii"))
        page.replace_contents(stream)
    writer.write(path)


def main():
    with TemporaryDirectory(prefix="pyagent-attachment-demo-") as directory:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        home = root / "home"
        home.mkdir()
        env = root / "offline.env"
        env.write_text("", encoding="utf-8")
        (workspace / "build log.txt").write_text("line-one-omitted\nline-two-marker\n", encoding="utf-8")
        write_example_pdf(workspace / "guide.pdf")
        with Image.new("RGB", (4, 3), "green") as photo:
            photo.save(workspace / "photo.jpg")
        (home / "models.toml").write_text('''
[providers.mimo]
protocol = "anthropic"
base_url = "https://api.xiaomimimo.com/anthropic"
credential = { env = "EXAMPLE_KEY" }
[models.mimo]
provider = "mimo"
model = "mimo-v2.6-flash"
[providers.openai]
protocol = "openai_responses"
base_url = "https://api.openai.com/v1"
proxy_url = "http://127.0.0.1:7890"
credential = { env = "EXAMPLE_KEY" }
[models.sol]
provider = "openai"
model = "gpt-6.2-sol"
''', encoding="utf-8")
        calls = []

        def mimo(**request):
            calls.append(request)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="离线 MiMo 回复")],
                                   stop_reason="end_turn")

        def sol(**request):
            calls.append(request)
            return {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": "离线 Sol 回复"}]}]}

        clients = {"anthropic": SimpleNamespace(messages=SimpleNamespace(create=mimo), close=lambda: None),
                   "openai_responses": SimpleNamespace(responses=SimpleNamespace(create=sol), close=lambda: None)}
        providers = {name: replace(PROVIDERS[name], create_client=lambda _, sdk=sdk: sdk)
                     for name, sdk in clients.items()}
        colors = iter(("red", "blue"))
        clipboard = lambda: load_clipboard_attachment(lambda: Image.new("RGB", (4, 3), next(colors)))
        args = ["--workspace", str(workspace), "--agent-home", str(home), "--env-file", str(env),
                "--no-memory", "--trace", "off"]
        with (patch.dict("os.environ", {"EXAMPLE_KEY": "offline-fixture"}, clear=True),
              patch.dict(PROVIDERS, providers), patch("python_agent.attachment_cli.load_clipboard_attachment", clipboard),
              patch("python_agent.model_profiles.MODEL_ROOT", root / "unused-model-directory")):
            with patch("builtins.input", side_effect=[
                "/attach --clipboard", "/attach --clipboard", '/attach "photo.jpg"',
                '/attach "build log.txt" --lines 2-2', "/attach guide.pdf --pages 2-2", "请阅读合成附件", "/quit",
            ]):
                assert run_cli([*args, "--model", "mimo", "--sessions", "new"]) == 0
            (workspace / "photo.jpg").unlink()
            (workspace / "guide.pdf").unlink()
            with patch("builtins.input", side_effect=[
                "检查原会话快照", "/model use sol", "1", "y", "检查带入问答", "/quit",
            ]):
                assert run_cli([*args, "--sessions", "continue"]) == 0
        original, reopened, switched = calls
        for request in (original, reopened):
            assert request["model"] == "mimo-v2.6-flash"
            parts = request["messages"][0]["content"]
            assert sum(part["type"] == "image" for part in parts) == 3
            data = json.dumps(parts, ensure_ascii=False)
            assert "line-two-marker" in data and "page-two-marker" in data
            assert "line-one-omitted" not in data and "page-one-omitted" not in data
        assert switched["model"] == "gpt-6.2-sol"
        assert switched["input"][0] == {"role": "user", "content": "请阅读合成附件"}
        assert "data:image" not in json.dumps(switched["input"])
        print("离线示例通过：三张图、日志选行、PDF 选页、原模型续接及跨模型问答带入。")


if __name__ == "__main__":
    main()
