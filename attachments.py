from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError


MAX_FILES = 3
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TEXT = 60_000
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FILE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".docx": DOCX_MIME,
}
SIGNATURES = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "application/pdf": b"%PDF-",
}
END_MARKERS = {
    "image/jpeg": b"\xff\xd9",
    "image/png": b"IEND\xaeB\x60\x82",
    "application/pdf": b"%%EOF",
}


class AttachmentError(ValueError):
    pass


def read_attachment(filename):
    path = Path(filename)
    if path.suffix.lower() not in FILE_TYPES:
        raise AttachmentError("Поддерживаются JPG, PNG, PDF, TXT и DOCX.")
    try:
        with path.open("rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise AttachmentError(f"Не удалось прочитать «{path.name}».") from None
    attachment = (path.name, FILE_TYPES[path.suffix.lower()], data)
    check_attachments([attachment])
    return attachment


def attachment_text(mime_type, data):
    if mime_type == "text/plain":
        try:
            result = data.decode("utf-8-sig").strip()
        except UnicodeDecodeError:
            raise AttachmentError("Сохраните текстовый файл в кодировке UTF-8.") from None
    elif mime_type == DOCX_MIME:
        try:
            with ZipFile(BytesIO(data)) as document:
                item = document.getinfo("word/document.xml")
                if item.file_size > 2 * 1024 * 1024:
                    raise AttachmentError("DOCX содержит слишком много текста.")
                with document.open(item) as source:
                    xml = source.read(2 * 1024 * 1024 + 1)
                text = xml.decode("utf-8-sig")
                if len(xml) > 2 * 1024 * 1024 or "<!DOCTYPE" in text.upper():
                    raise AttachmentError("DOCX содержит неподдерживаемый текст.")
                root = ElementTree.fromstring(text)
        except (BadZipFile, KeyError, RuntimeError, OSError, EOFError, CompressionError,
                UnicodeDecodeError, ElementTree.ParseError):
            raise AttachmentError("Не удалось прочитать текст DOCX.") from None
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in root.iter(namespace + "p"):
            value = "".join(node.text or "" for node in paragraph.iter(namespace + "t")).strip()
            if value:
                paragraphs.append(value)
        result = "\n".join(paragraphs)
    else:
        raise AttachmentError("Неизвестный тип текстового документа.")
    if not result or "\x00" in result:
        raise AttachmentError("Документ должен содержать читаемый текст. Для отсканированной страницы выберите PDF или фото.")
    if len(result) > MAX_TEXT:
        raise AttachmentError("В текстовом вложении должно быть не больше 60 000 символов.")
    return result


def check_attachments(attachments):
    if len(attachments) > MAX_FILES:
        raise AttachmentError("К одной задаче можно прикрепить до трёх файлов.")
    for attachment in attachments:
        if not isinstance(attachment, (list, tuple)) or len(attachment) != 3:
            raise AttachmentError("Укажите название, тип и содержимое файла.")
        name, mime_type, data = attachment
        if not isinstance(name, str) or not 1 <= len(name) <= 255 or "/" in name or "\\" in name or any(ord(char) < 32 for char in name):
            raise AttachmentError("Выберите файл с обычным именем длиной до 255 символов.")
        if not isinstance(mime_type, str) or FILE_TYPES.get(Path(name).suffix.lower()) != mime_type:
            raise AttachmentError("Поддерживаются JPG, PNG, PDF, TXT и DOCX.")
        if not isinstance(data, bytes) or not data or len(data) > MAX_FILE_BYTES:
            raise AttachmentError(f"Размер «{name}» должен быть больше нуля и не превышать 4 МБ.")
        if mime_type in SIGNATURES:
            if not data.startswith(SIGNATURES[mime_type]):
                raise AttachmentError(f"Формат «{name}» не соответствует его расширению.")
            if END_MARKERS[mime_type] not in data:
                raise AttachmentError(f"Файл «{name}» повреждён или загружен не полностью.")
        else:
            attachment_text(mime_type, data)
