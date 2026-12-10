"""Prepare local snapshots of chat attachments within the per-message limits."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from ..infrastructure.clipboard import ClipboardError, read_clipboard_image
from ..infrastructure.workspace import Workspace
from .pdf_text import MAX_PDF_BYTES, MAX_PDF_PAGES, PdfTextError, extract_pdf_text


MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 16 * 1024 * 1024
MAX_TEXT_BYTES = 128 * 1024
MAX_IMAGE_PIXELS = 32 * 1024 * 1024
IMAGE_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg"}
IMAGE_EXTENSIONS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
UTF8_BOM = b"\xef\xbb\xbf"
NON_TEXT = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")


class AttachmentError(ValueError):
    """A local attachment failure suitable to show when editing the draft."""


@dataclass(frozen=True)
class AttachmentRef:
    attachment_id: str
    name: str
    kind: str
    media_type: str
    size: int
    selected_range: tuple[int, int] | None = None

    def to_dict(self) -> dict:
        data = {
            "attachment_id": self.attachment_id,
            "name": self.name,
            "kind": self.kind,
            "media_type": self.media_type,
            "size": self.size,
        }
        if self.selected_range is not None:
            data["selected_range"] = list(self.selected_range)
        return data

    @classmethod
    def from_dict(cls, data: Mapping) -> "AttachmentRef":
        if not isinstance(data, Mapping):
            raise AttachmentError("附件引用格式无效。")
        selected_range = _checked_range(data.get("selected_range"), "附件范围")
        attachment_id, name = data.get("attachment_id"), data.get("name")
        kind, media_type, size = data.get("kind"), data.get("media_type"), data.get("size")
        if (not isinstance(attachment_id, str) or not re.fullmatch(r"[a-f0-9]{32}", attachment_id)
                or not isinstance(name, str) or not name or not isinstance(media_type, str)
                or kind not in ("image", "text", "pdf") or type(size) is not int
                or not 0 <= size <= (MAX_IMAGE_BYTES if kind == "image" else MAX_TEXT_BYTES)):
            raise AttachmentError("附件引用格式无效。")
        return cls(attachment_id, name, kind, media_type, size, selected_range)


@dataclass(frozen=True)
class PreparedAttachment:
    ref: AttachmentRef
    data: bytes
    missing_pages: tuple[int, ...] = ()


def _checked_range(value, option):
    if value is None:
        return None
    if (not isinstance(value, (tuple, list)) or len(value) != 2
            or any(type(number) is not int for number in value)
            or value[0] < 1 or value[1] < value[0]):
        raise AttachmentError(f"{option} 必须为从 1 开始的起止范围，起点不能大于终点。")
    return value[0], value[1]


def _resolve_file(workspace: Workspace, supplied: Path) -> Path:
    if os.name == "nt":
        reserved = getattr(os.path, "isreserved", lambda name: Path(name).is_reserved())
        if supplied.drive.startswith("\\\\") or any(reserved(part) for part in supplied.parts
                                                      if part != supplied.anchor and part != ".."):
            raise AttachmentError("仅支持本地普通文件路径。")
    if supplied.anchor and not supplied.is_absolute():
        raise AttachmentError("请输入完整的绝对路径，或从工作区根目录开始的相对路径。")
    candidate = supplied if supplied.is_absolute() else workspace.root / supplied
    if workspace.is_excluded(Path(os.path.abspath(candidate))):
        raise AttachmentError("不能添加 Agent Home（用户数据目录）中的文件。")
    resolved = candidate.resolve(strict=True)
    if workspace.is_excluded(resolved):
        raise AttachmentError("不能添加 Agent Home（用户数据目录）中的文件。")
    if not supplied.is_absolute() and not resolved.is_relative_to(workspace.root):
        raise AttachmentError("相对路径超出工作区。请使用你要读取的完整文件路径。")
    return resolved


def _open_regular_file(path: Path):
    original = path.stat()
    if not stat.S_ISREG(original.st_mode):
        raise AttachmentError("仅支持普通文件。")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(original, opened):
            raise AttachmentError("文件在读取前发生变化，请重新添加。")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def _image_module():
    try:
        from PIL import Image
    except ImportError:
        raise AttachmentError("当前环境缺少 Pillow。请同步项目依赖后重试。") from None
    return Image


def _check_image_size(image) -> None:
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise AttachmentError("图像尺寸超过 32 Mi 像素，请缩小图片后重试。")


def _file_image_format(data: bytes, expected: str | None) -> str:
    image_type = _image_module()
    try:
        with image_type.open(BytesIO(data), formats=list(IMAGE_FORMATS)) as image:
            _check_image_size(image)
            image_format = image.format
            if expected is not None and image_format != expected:
                raise AttachmentError("图片内容与扩展名不符。请使用对应的 PNG 或 JPEG 文件。")
            image.verify()
        # JPEG verify() alone does not decode or reject truncated pixel data.
        with image_type.open(BytesIO(data), formats=list(IMAGE_FORMATS)) as image:
            image.load()
    except (image_type.DecompressionBombError, image_type.DecompressionBombWarning):
        raise AttachmentError("图像尺寸超过解码上限，请缩小后重试。") from None
    except (OSError, SyntaxError, ValueError, OverflowError, MemoryError) as exc:
        if isinstance(exc, AttachmentError):
            raise
        raise AttachmentError("图片损坏或格式无效。请使用有效的 PNG 或 JPEG 图片。") from None
    return image_format


def _read_limited(handle, limit: int, hint: str) -> bytes:
    data = handle.read(limit + 1)
    if len(data) > limit:
        raise AttachmentError(hint)
    return data


def _read_text(handle, selected_range: tuple[int, int] | None) -> bytes:
    if handle.peek(3).startswith(UTF8_BOM):
        handle.read(len(UTF8_BOM))
    hint = "文本最多 128 KiB，请用 --lines 选择较小范围。"
    if selected_range is None:
        data = _read_limited(handle, MAX_TEXT_BYTES, hint)
    else:
        first, last = selected_range
        for _ in range(1, first):
            # Discard preceding lines in chunks, including unusually long log lines.
            while (chunk := handle.readline(64 * 1024)) and not chunk.endswith(b"\n"):
                pass
            if not chunk:
                raise AttachmentError("所选行范围超出文件行数，请调整 --lines。")
        selected = bytearray()
        for _ in range(first, last + 1):
            line = handle.readline(MAX_TEXT_BYTES - len(selected) + 1)
            if not line:
                raise AttachmentError("所选行范围超出文件行数，请调整 --lines。")
            selected.extend(line)
            if len(selected) > MAX_TEXT_BYTES:
                raise AttachmentError(hint)
        data = bytes(selected)
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        raise AttachmentError("文本编码无效，请选择 UTF-8 文本、PNG/JPEG 或 PDF。") from None
    if NON_TEXT.search(decoded):
        raise AttachmentError("文件含二进制内容，请选择 UTF-8 文本、PNG/JPEG 或 PDF。")
    return data


def _prepared(name, kind, media_type, data, selected_range=None, missing_pages=()):
    ref = AttachmentRef(uuid4().hex, name, kind, media_type, len(data), selected_range)
    return PreparedAttachment(ref, data, missing_pages)


def load_file_attachment(workspace: Workspace, path: str, *, lines=None, pages=None) -> PreparedAttachment:
    """Read an explicitly selected ordinary file and capture its attachment bytes."""
    supplied = Path(path)
    name = supplied.name
    if not name:
        raise AttachmentError("请输入要添加的普通文件路径。")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise AttachmentError("文件名含控制字符，请重命名后再添加。")
    try:
        lines = _checked_range(lines, "--lines")
        pages = _checked_range(pages, "--pages")
        if lines is not None and pages is not None:
            raise AttachmentError("请在 --lines 和 --pages 中选择一种范围。")
        with _open_regular_file(_resolve_file(workspace, supplied)) as handle:
            header = handle.peek(8)
            extension = supplied.suffix.lower()
            image_format = IMAGE_EXTENSIONS.get(extension)
            if extension == ".pdf" or (not image_format and header.startswith(b"%PDF-")):
                if lines is not None:
                    raise AttachmentError("PDF 请选择 --pages 页码范围。")
                if not header.startswith(b"%PDF-"):
                    raise AttachmentError("PDF 文件损坏或格式无效。")
                if pages is not None and pages[1] - pages[0] + 1 > MAX_PDF_PAGES:
                    raise AttachmentError("每个 PDF 最多选择 20 页，请用 --pages 缩小范围。")
                data = _read_limited(handle, MAX_PDF_BYTES, "PDF 原文件超过 64 MiB，请拆分文件后添加。")
                data, page_range, missing = extract_pdf_text(data, pages, MAX_TEXT_BYTES)
                return _prepared(name, "pdf", "text/plain", data, page_range, missing)
            if image_format or header.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
                if lines is not None or pages is not None:
                    raise AttachmentError("图片附件不支持 --lines 或 --pages。")
                data = _read_limited(handle, MAX_IMAGE_BYTES, "单张图片最多 8 MiB，请缩小图片后重试。")
                media_type = IMAGE_FORMATS[_file_image_format(data, image_format)]
                return _prepared(name, "image", media_type, data)
            if pages is not None:
                raise AttachmentError("--pages 只适用于 PDF 文件。文本可用 --lines 选择行范围。")
            return _prepared(name, "text", "text/plain", _read_text(handle, lines), lines)
    except (AttachmentError, PdfTextError) as exc:
        raise AttachmentError(f"无法添加 {name}。{exc}") from None
    except FileNotFoundError:
        raise AttachmentError(f"找不到文件 {name}，请检查路径。") from None
    except (OSError, RuntimeError, ValueError):
        raise AttachmentError(f"无法读取 {name}，请检查文件权限和路径。") from None


class _LimitedPngBuffer(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_IMAGE_BYTES:
            raise AttachmentError("截图转换为 PNG 后超过 8 MiB，请裁剪后重试。")
        return super().write(data)


def _clipboard_png(image) -> bytes:
    _check_image_size(image)
    with _LimitedPngBuffer() as output, image.convert("RGBA" if "A" in image.getbands() else "RGB") as converted:
        converted.save(output, format="PNG")
        return output.getvalue()


def load_clipboard_attachment(reader=read_clipboard_image) -> PreparedAttachment:
    """Read one clipboard image, using PNG bytes for its draft snapshot."""
    try:
        value = reader()
        if isinstance(value, (list, tuple)):
            raise AttachmentError("剪贴板中是文件列表。请用 /attach 加上图片文件路径。")
        if value is None:
            raise AttachmentError("剪贴板中没有图片。请先复制截图，或用 /attach 添加图片文件。")
        image_type = _image_module()
        if isinstance(value, bytes):
            if len(value) > MAX_IMAGE_BYTES:
                raise AttachmentError("剪贴板图片最多 8 MiB，请裁剪后重试。")
            _file_image_format(value, None)
            with image_type.open(BytesIO(value), formats=list(IMAGE_FORMATS)) as image:
                data = value if image.format == "PNG" else _clipboard_png(image)
        elif isinstance(value, image_type.Image):
            with value:
                data = _clipboard_png(value)
        else:
            raise AttachmentError("剪贴板中没有图片。请先复制截图，或用 /attach 添加图片文件。")
    except AttachmentError:
        raise
    except ClipboardError as exc:
        raise AttachmentError(str(exc)) from None
    except (OSError, SyntaxError, ValueError, OverflowError, MemoryError):
        raise AttachmentError("无法读取剪贴板图片，请重新复制或用 /attach 添加图片文件。") from None
    return _prepared("clipboard.png", "image", "image/png", data)


def validate_attachment_limits(items: Iterable[PreparedAttachment | AttachmentRef]) -> None:
    """Validate a single draft's shared count and byte limits."""
    images = []
    texts = []
    for item in items:
        ref = item.ref if isinstance(item, PreparedAttachment) else item
        if ref.kind == "image":
            if ref.size > MAX_IMAGE_BYTES:
                raise AttachmentError("单张图片最多 8 MiB，请缩小图片后重试。")
            images.append(ref.size)
        elif ref.kind in {"text", "pdf"}:
            selected = _checked_range(ref.selected_range, "附件范围")
            if ref.kind == "pdf" and selected is not None and selected[1] - selected[0] + 1 > MAX_PDF_PAGES:
                raise AttachmentError("每个 PDF 最多选择 20 页，请用 --pages 缩小范围。")
            texts.append(ref.size)
        else:
            raise AttachmentError("附件类型无效，请重新添加。")
    if len(images) > 3:
        raise AttachmentError("每条消息最多 3 张图片，文件图片和截图共用额度。")
    if sum(images) > MAX_TOTAL_IMAGE_BYTES:
        raise AttachmentError("每条消息的图片合计最多 16 MiB，请移除部分图片。")
    if len(texts) > 3:
        raise AttachmentError("每条消息最多 3 个文本和 PDF 附件，请移除部分文件。")
    if sum(texts) > MAX_TEXT_BYTES:
        raise AttachmentError("每条消息的文本和 PDF 正文合计最多 128 KiB，请缩小选区。")
