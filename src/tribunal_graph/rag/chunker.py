import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    title: str
    section: str
    chunk_id: str
    source_path: str
    content: str


def _sections(text):
    headings = {}
    lines = []
    for line in text.splitlines():
        match = re.match(r"^(#{1,3})\s+(.+)", line)
        if not match:
            lines.append(line)
            continue
        if lines:
            yield " / ".join(headings.values()), "\n".join(lines).strip()
            lines.clear()
        level = len(match[1])
        headings = {k: v for k, v in headings.items() if k < level}
        headings[level] = match[2].strip()
    if lines:
        yield " / ".join(headings.values()), "\n".join(lines).strip()


def _windows(body):
    while len(body) > 480:
        end = body.rfind("\n\n", 320, 481)
        if end < 0:
            end = body.rfind("\n", 320, 481)
        if end < 0:
            end = 480
        yield body[:end]
        body = body[end - 60:]
    if body:
        yield body


def chunk_directory(corpus_dir: Path) -> list[Chunk]:
    chunks = []
    for path in sorted(corpus_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
            continue
        text = path.read_text(encoding="utf-8-sig")
        heading = re.search(r"^# [ \t]*(.+)", text, re.M)
        title = heading[1].strip() if heading else path.stem
        prefix = re.match(r"^(\d+)_", path.name)
        doc_id = "doc" + prefix[1] if prefix else path.relative_to(corpus_dir).as_posix()
        if any(c.doc_id == doc_id for c in chunks):
            doc_id = path.relative_to(corpus_dir).as_posix()
        index = 0
        for section, body in _sections(text):
            for content in _windows(body):
                index += 1
                chunks.append(Chunk(doc_id, title, section or title, f"{doc_id}#c{index:02d}",
                                    str(path), content))
    return chunks
