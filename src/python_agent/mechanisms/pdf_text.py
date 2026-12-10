"""Extract selected PDF pages in a bounded, short-lived parser process."""

from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys


MAX_PDF_BYTES = 64 * 1024 * 1024
MAX_PDF_PAGES = 20
MAX_PAGE_STREAM_BYTES = 4 * 1024 * 1024
PARSER_TIMEOUT_SECONDS = 12


class PdfTextError(ValueError):
    """A sanitized local PDF extraction failure."""


def extract_pdf_text(data: bytes, pages: tuple[int, int] | None, max_text_bytes: int):
    """Return UTF-8 text, the inclusive page range, and pages without text."""
    if len(data) > MAX_PDF_BYTES:
        raise PdfTextError("PDF 原文件超过 64 MiB，请拆分文件后添加。")
    selection = [] if pages is None else [str(number) for number in pages]
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), str(max_text_bytes), *selection],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=PARSER_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=True,
        )
        response = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise PdfTextError("PDF 解析超过时间上限，请缩小选取范围或拆分 PDF。") from None
    except (OSError, subprocess.CalledProcessError, ValueError):
        raise PdfTextError("无法解析 PDF，请确认文件完整或拆分后重试。") from None
    if "error" in response:
        raise PdfTextError(response["error"])
    return response["text"].encode("utf-8"), tuple(response["pages"]), tuple(response["missing"])


def _extract(data: bytes, pages: tuple[int, int] | None, max_text_bytes: int) -> dict:
    try:
        from pypdf import PdfReader, apply_configuration
    except ImportError:
        raise PdfTextError("当前环境缺少 pypdf。请同步项目依赖后重试。") from None

    with apply_configuration(
        array_based_stream_maximum_output_length=MAX_PAGE_STREAM_BYTES,
        zlib_maximum_output_length=MAX_PAGE_STREAM_BYTES,
        lzw_maximum_output_length=MAX_PAGE_STREAM_BYTES,
        brotli_maximum_output_length=MAX_PAGE_STREAM_BYTES,
        run_length_maximum_output_length=MAX_PAGE_STREAM_BYTES,
        stream_decoding_work_maximum_length=16 * MAX_PAGE_STREAM_BYTES,
        stream_parsing_work_maximum_count=200_000,
        page_tree_maximum_entries=20_000,
        page_tree_maximum_page_entries=20_000,
        xform_maximum_invocations_per_extraction=1_000,
        jbig2dec_binary=None,
    ):
        reader = PdfReader(BytesIO(data), root_object_recovery_limit=1_000,
                           xref_stream_maximum_entries=100_000, xref_rebuild_maximum_entries=100_000)
        if reader.is_encrypted:
            raise PdfTextError("PDF 已加密，请另存为无密码的 PDF 或用截图添加。")
        page_count = len(reader.pages)
        if page_count == 0:
            raise PdfTextError("PDF 没有可读取的页面。")
        first, last = pages or (1, page_count)
        if not 1 <= first <= last <= page_count:
            raise PdfTextError(f"所选页范围超出 PDF 的 {page_count} 页，请调整 --pages。")
        if last - first + 1 > MAX_PDF_PAGES:
            raise PdfTextError("每个 PDF 最多选择 20 页，请用 --pages 缩小范围。")

        text_parts = []
        missing = []
        text_size = 0
        for number in range(first, last + 1):
            page = reader.pages[number - 1]
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > MAX_PAGE_STREAM_BYTES:
                raise PdfTextError(f"PDF 第 {number} 页的内容流超过解析上限，请跳过此页或用截图添加。")
            text = page.extract_text().strip()
            if not text:
                missing.append(number)
                continue
            section = f"第 {number} 页\n{text}"
            text_size += len(section.encode("utf-8")) + (2 if text_parts else 0)
            if text_size > max_text_bytes:
                raise PdfTextError("PDF 提取正文最多 128 KiB，请用 --pages 选择较小范围。")
            text_parts.append(section)
        if not text_parts:
            raise PdfTextError("所选 PDF 页没有可提取的文本，请把需要的页面用截图添加。")
        return {"text": "\n\n".join(text_parts), "pages": [first, last], "missing": missing}


def _worker() -> None:
    max_text_bytes = int(sys.argv[1])
    pages = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) == 4 else None
    try:
        data = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
        if len(data) > MAX_PDF_BYTES:
            raise PdfTextError("PDF 原文件超过 64 MiB，请拆分文件后添加。")
        response = _extract(data, pages, max_text_bytes)
    except PdfTextError as exc:
        response = {"error": str(exc)}
    except (MemoryError, RecursionError):
        response = {"error": "PDF 超过解析资源上限，请拆分 PDF 或用截图添加。"}
    except Exception:
        # Parser exceptions can include the attached data in their messages.
        response = {"error": "PDF 损坏或超过解析资源上限，请确认文件完整或拆分后重试。"}
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    _worker()
