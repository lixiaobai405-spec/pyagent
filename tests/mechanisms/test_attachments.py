from dataclasses import replace
from io import BytesIO
import os

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.attachments import (
    AttachmentError,
    AttachmentRef,
    load_clipboard_attachment,
    load_file_attachment,
    validate_attachment_limits,
)


def test_reads_only_requested_utf8_lines_and_preserves_original_endings(tmp_path):
    workspace = Workspace(tmp_path)
    path = tmp_path / "构建 日志.log"
    path.write_bytes(b"\xef\xbb\xbf" + "第一行\r\n第二行\r\n最后一行".encode())

    first = load_file_attachment(workspace, path.name, lines=(1, 1))
    selected = load_file_attachment(workspace, path.name, lines=(2, 3))

    assert first.data == "第一行\r\n".encode()
    assert selected.data == "第二行\r\n最后一行".encode()
    assert selected.ref.name == "构建 日志.log"
    assert selected.ref.kind == "text"
    assert selected.ref.size == len(selected.data)
    assert selected.ref.selected_range == (2, 3)
    assert AttachmentRef.from_dict(selected.ref.to_dict()) == selected.ref


def _image_bytes(format):
    with BytesIO() as output, Image.new("RGB", (9, 7), "blue") as image:
        image.save(output, format=format)
        return output.getvalue()


def _write_pdf(path, *pages, encrypted=False):
    writer = PdfWriter()
    for page_contents in pages:
        page = writer.add_blank_page(width=300, height=300)
        if page_contents is not None:
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                     NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            stream = DecodedStreamObject()
            stream.set_data(page_contents)
            page.replace_contents(stream)
    if encrypted:
        writer.encrypt("synthetic-test-password")
    writer.write(path)


def _pdf_text(text):
    return f"BT /F1 12 Tf 30 100 Td ({text}) Tj ET".encode("ascii")


def test_reads_an_explicit_external_absolute_path(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = tmp_path / "outside.txt"
    source.write_bytes(b"external")

    loaded = load_file_attachment(Workspace(project), str(source))

    assert loaded.ref.name == "outside.txt"
    assert loaded.data == b"external"
    with pytest.raises(AttachmentError, match="超出工作区") as error:
        load_file_attachment(Workspace(project), "../outside.txt")
    assert str(tmp_path) not in str(error.value)


def test_cannot_attach_agent_home_file_by_relative_or_absolute_path(tmp_path):
    agent_home = tmp_path / "agent-home"
    agent_home.mkdir()
    source = agent_home / "session.jsonl"
    source.write_bytes(b"private test data")
    workspace = Workspace(tmp_path, excluded_root=agent_home)

    for path in ("agent-home/session.jsonl", str(source)):
        with pytest.raises(AttachmentError, match="Agent Home") as error:
            load_file_attachment(workspace, path)
        assert str(tmp_path) not in str(error.value)


def test_relative_links_follow_the_resolved_workspace_boundary(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"external")
    link = project / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Symbolic link creation is unavailable")

    with pytest.raises(AttachmentError, match="超出工作区"):
        load_file_attachment(Workspace(project), link.name)
    assert load_file_attachment(Workspace(project), str(link)).data == b"external"


def test_rejects_directories_and_missing_files_without_leaking_paths(tmp_path):
    directory = tmp_path / "folder"
    directory.mkdir()
    workspace = Workspace(tmp_path)

    with pytest.raises(AttachmentError, match="普通文件") as error:
        load_file_attachment(workspace, str(directory))
    assert str(tmp_path) not in str(error.value)
    with pytest.raises(AttachmentError, match="找不到") as error:
        load_file_attachment(workspace, str(directory / "missing.log"))
    assert str(tmp_path) not in str(error.value)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO path is POSIX only")
def test_rejects_a_named_pipe_without_blocking(tmp_path):
    os.mkfifo(tmp_path / "input.log")

    with pytest.raises(AttachmentError, match="普通文件"):
        load_file_attachment(Workspace(tmp_path), "input.log")


def test_large_logs_are_read_only_for_the_selected_range(tmp_path):
    path = tmp_path / "large.log"
    path.write_bytes(b"x" * (512 * 1024) + b"\nlast")
    workspace = Workspace(tmp_path)

    assert load_file_attachment(workspace, path.name, lines=(2, 2)).data == b"last"
    with pytest.raises(AttachmentError, match="128 KiB"):
        load_file_attachment(workspace, path.name)
    with pytest.raises(AttachmentError, match="128 KiB"):
        load_file_attachment(workspace, path.name, lines=(1, 1))


@pytest.mark.parametrize("lines", [(0, 1), (2, 1), (3, 3), (2, 3)])
def test_rejects_invalid_or_out_of_bounds_line_ranges(tmp_path, lines):
    path = tmp_path / "two.log"
    path.write_bytes(b"first\nsecond\n")

    with pytest.raises(AttachmentError, match="范围"):
        load_file_attachment(Workspace(tmp_path), path.name, lines=lines)


def test_images_use_the_actual_file_format_and_keep_original_bytes(tmp_path):
    workspace = Workspace(tmp_path)
    for name, format, media_type in (("test.PNG", "PNG", "image/png"), ("test.jpg", "JPEG", "image/jpeg")):
        data = _image_bytes(format)
        (tmp_path / name).write_bytes(data)
        uploaded = load_file_attachment(workspace, name)

        assert (uploaded.ref.kind, uploaded.ref.media_type, uploaded.data) == ("image", media_type, data)
        with pytest.raises(AttachmentError, match="不支持 --lines"):
            load_file_attachment(workspace, name, lines=(1, 1))


def test_corrupt_and_mislabeled_images_are_rejected(tmp_path):
    workspace = Workspace(tmp_path)
    sources = {"broken.png": b"not a PNG", "wrong.jpg": _image_bytes("PNG"), "truncated.jpg": _image_bytes("JPEG")[:-10]}
    for name, data in sources.items():
        (tmp_path / name).write_bytes(data)
        with pytest.raises(AttachmentError, match="图片"):
            load_file_attachment(workspace, name)


def test_a_pdf_cannot_be_disguised_with_an_image_extension(tmp_path):
    path = tmp_path / "misnamed.png"
    _write_pdf(path, _pdf_text("A PDF, not an image"))

    with pytest.raises(AttachmentError, match="图片"):
        load_file_attachment(Workspace(tmp_path), path.name)


def test_text_attachment_rejects_invalid_utf8_and_binary_content(tmp_path):
    workspace = Workspace(tmp_path)
    path = tmp_path / "bad.log"
    for data in (b"ascii\x00text", b"ascii\xfftext"):
        path.write_bytes(data)
        with pytest.raises(AttachmentError, match="UTF-8"):
            load_file_attachment(workspace, path.name)


def test_clipboard_image_is_normalized_and_files_are_not_opened(tmp_path):
    from_jpeg = load_clipboard_attachment(lambda: _image_bytes("JPEG"))
    assert from_jpeg.ref.media_type == "image/png"
    with Image.open(BytesIO(from_jpeg.data)) as image:
        assert image.format == "PNG"
        assert image.size == (9, 7)

    with pytest.raises(AttachmentError, match="文件列表"):
        load_clipboard_attachment(lambda: [str(tmp_path / "synthetic.png")])
    with pytest.raises(AttachmentError, match="没有图片"):
        load_clipboard_attachment(lambda: None)


def test_pdf_text_uses_original_page_numbers_and_marks_empty_pages(tmp_path):
    pdf = tmp_path / "manual.pdf"
    _write_pdf(pdf, _pdf_text("One"), _pdf_text("Two"), None, _pdf_text("Four"))

    uploaded = load_file_attachment(Workspace(tmp_path), pdf.name, pages=(2, 4))

    assert uploaded.data == "第 2 页\nTwo\n\n第 4 页\nFour".encode()
    assert uploaded.ref.selected_range == (2, 4)
    assert uploaded.ref.kind == "pdf"
    assert uploaded.ref.size == len(uploaded.data)
    assert uploaded.missing_pages == (3,)


def test_pdf_validates_selected_pages_and_reports_blank_and_encrypted_files(tmp_path):
    workspace = Workspace(tmp_path)
    pdf = tmp_path / "mixed.pdf"
    _write_pdf(pdf, _pdf_text("One"), None)

    with pytest.raises(AttachmentError, match="超出 PDF 的 2 页"):
        load_file_attachment(workspace, pdf.name, pages=(2, 3))
    with pytest.raises(AttachmentError, match="截图"):
        load_file_attachment(workspace, pdf.name, pages=(2, 2))
    with pytest.raises(AttachmentError, match="--pages"):
        load_file_attachment(workspace, pdf.name, lines=(1, 1))

    _write_pdf(pdf, _pdf_text("Encrypted"), encrypted=True)
    with pytest.raises(AttachmentError, match="加密"):
        load_file_attachment(workspace, pdf.name)


def test_an_explicit_range_can_select_pages_from_a_large_pdf(tmp_path):
    workspace = Workspace(tmp_path)
    pdf = tmp_path / "large.pdf"
    _write_pdf(pdf, *([None] * 20), _pdf_text("Last page"))

    assert load_file_attachment(workspace, pdf.name, pages=(21, 21)).data == "第 21 页\nLast page".encode()
    with pytest.raises(AttachmentError, match="最多选择 20 页"):
        load_file_attachment(workspace, pdf.name)


def test_pdf_byte_limit_includes_its_page_heading(tmp_path):
    pdf = tmp_path / "large-text.pdf"
    heading_size = len("第 1 页\n".encode())
    content = "a" * (128 * 1024 - heading_size)
    _write_pdf(pdf, _pdf_text(content))
    workspace = Workspace(tmp_path)

    assert len(load_file_attachment(workspace, pdf.name).data) == 128 * 1024
    _write_pdf(pdf, _pdf_text(content + "a"))
    with pytest.raises(AttachmentError, match="128 KiB"):
        load_file_attachment(workspace, pdf.name)


def test_images_share_limits_for_both_files_and_clipboard(tmp_path):
    path = tmp_path / "file.jpg"
    path.write_bytes(_image_bytes("JPEG"))
    file_image = load_file_attachment(Workspace(tmp_path), path.name)
    screenshot = load_clipboard_attachment(lambda: _image_bytes("PNG"))
    validate_attachment_limits([file_image, screenshot, screenshot])
    with pytest.raises(AttachmentError, match="最多 3 张"):
        validate_attachment_limits([file_image, screenshot, screenshot, file_image])

    eight_mib = 8 * 1024 * 1024
    large_image = replace(file_image.ref, size=eight_mib)
    validate_attachment_limits([large_image, large_image])
    with pytest.raises(AttachmentError, match="16 MiB"):
        validate_attachment_limits([large_image, large_image, screenshot.ref])
    with pytest.raises(AttachmentError, match="8 MiB"):
        validate_attachment_limits([replace(large_image, size=eight_mib + 1)])


def test_text_and_pdf_share_count_and_byte_limits():
    half = 64 * 1024
    text = AttachmentRef("one", "build.log", "text", "text/plain", half)
    pdf = AttachmentRef("two", "manual.pdf", "pdf", "text/plain", half, (1, 20))
    empty = replace(text, size=0)

    validate_attachment_limits([text, pdf, empty])
    with pytest.raises(AttachmentError, match="最多 3 个"):
        validate_attachment_limits([text, pdf, empty, empty])
    with pytest.raises(AttachmentError, match="128 KiB"):
        validate_attachment_limits([text, replace(pdf, size=half + 1)])
    with pytest.raises(AttachmentError, match="20 页"):
        validate_attachment_limits([replace(pdf, selected_range=(1, 21))])
