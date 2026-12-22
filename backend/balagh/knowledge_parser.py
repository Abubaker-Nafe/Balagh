# Parse uploaded Markdown, text or PDF into safe string sections while enforcing file and extraction limits.
import json
import logging
import re
import sys
import unicodedata
from io import BytesIO

from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 400_000
MAX_PAGES = 100
MARKDOWN_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")


class DocumentRejected(ValueError):
    pass


class SourceSection(BaseModel):
    section: str
    page: int | None = None
    content: str


def clean_text(content: str) -> str:
    if any(unicodedata.category(char) == "Cc" and char not in "\t\r\n" for char in content):
        raise DocumentRejected("Document contains invalid control characters.")
    return "".join(char for char in content if unicodedata.category(char) != "Cf").strip()


# Retain Markdown headings as section metadata and collect text for each section.
def text_sections(content: str, file_type: str) -> list[SourceSection]:
    if file_type == "txt":
        return [SourceSection(section="Text", content=content)]
    sections = []
    heading = "Introduction"
    lines: list[str] = []
    for line in content.splitlines():
        match = MARKDOWN_HEADING.match(line)
        if match:
            if lines:
                sections.append(SourceSection(section=heading, content="\n".join(lines)))
            heading, lines = match[1][:180], []
        lines.append(line)
    if lines:
        sections.append(SourceSection(section=heading, content="\n".join(lines)))
    return sections


# Decode UTF-8 or extract PDF pages, with size, encryption and format checks.
def read_sections(data: bytes, file_type: str) -> list[SourceSection]:
    if not data or len(data) > MAX_FILE_BYTES:
        raise DocumentRejected("Upload a nonempty file of at most 5 MiB.")
    if file_type != "pdf":
        try:
            return text_sections(clean_text(data.decode("utf-8-sig")), file_type)
        except UnicodeError:
            raise DocumentRejected("Text documents must use UTF-8.") from None
    if not data.startswith(b"%PDF-"):
        raise DocumentRejected("The file does not have a PDF header.")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise DocumentRejected("Encrypted PDFs are not supported.")
        if len(reader.pages) > MAX_PAGES:
            raise DocumentRejected("PDFs must contain at most 100 pages.")
        sections = []
        size = 0
        for page_number, page in enumerate(reader.pages, 1):
            # Keep page boundaries. Default extraction handles right-to-left text.
            content = clean_text(page.extract_text())
            size += len(content)
            if size > MAX_EXTRACTED_CHARS:
                raise DocumentRejected("The extracted document exceeds the text limit.")
            if content:
                sections.append(SourceSection(section=f"Page {page_number}", page=page_number, content=content))
        return sections
    except (PdfReadError, UnicodeError, RecursionError, KeyError):
        raise DocumentRejected("The PDF is malformed or unreadable.") from None


def main() -> None:
    # This process reads bytes from stdin and writes JSON only. In particular
    # it never opens PDF attachments, executes actions, or resolves links.
    if sys.platform != "win32":
        import resource

        memory = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    logging.disable(logging.CRITICAL)
    try:
        sections = read_sections(sys.stdin.buffer.read(MAX_FILE_BYTES + 1), sys.argv[1])
        if not any(section.content.strip() for section in sections):
            raise DocumentRejected("No searchable text was found. For scanned PDFs, upload a text copy.")
        if sum(len(section.content) for section in sections) > MAX_EXTRACTED_CHARS:
            raise DocumentRejected("The extracted document exceeds the text limit.")
        payload = {"sections": [section.model_dump() for section in sections]}
    except DocumentRejected as error:
        payload = {"error": str(error)}
    sys.stdout.write(json.dumps(payload, ensure_ascii=True))


if __name__ == "__main__":
    main()
