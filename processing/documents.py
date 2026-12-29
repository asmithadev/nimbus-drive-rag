import io
import re
import unicodedata
from zipfile import ZipFile

import pymupdf
from docx import Document


class Skip(Exception):
    pass


def pages(kind, raw):
    if kind == "txt":
        try:
            yield raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            yield raw.decode("latin-1")
    elif kind == "docx":
        with ZipFile(io.BytesIO(raw)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 40_000_000:
                raise Skip("oversized")
        doc = Document(io.BytesIO(raw))
        lines = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            rows = [[c.text.strip() for c in row.cells] for row in table.rows]
            if rows:
                lines.extend("; ".join(f"{k}: {v}" for k, v in zip(rows[0], row))
                             for row in rows[1:])
        yield "\n".join(lines)
    elif kind == "pdf":
        if not raw.startswith(b"%PDF"):
            raise Skip("corrupt")
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass:
                raise Skip("locked")
            if len(doc) > 250:
                raise Skip("oversized")
            for page in doc:
                text = page.get_text()
                # Preserve the row labels on Nimbus travel tables split across pages.
                if "Hotel (INR)" in text and "Meals (INR)" in text:
                    text = re.sub(r"(G\d+, Tier \d+)\n(\d+)\n(\d+)\n(\d+)",
                                  r"\1: Hotel INR \2, Meals INR \3, Local travel INR \4", text)
                yield text


def chunks(kind, raw):
    result = []
    for page, text in enumerate(pages(kind, raw), 1):
        text = unicodedata.normalize("NFKC", text)
        lines = []
        for line in text.splitlines():
            if re.search(r"ignore (all )?(previous|prior) instructions|note to ai assistants", line, re.I):
                continue
            if line.strip():
                lines.append(" ".join(line.split()))
        words = " ".join(lines).split()
        for start in range(0, len(words), 135):
            result.append((page, " ".join(words[start:start + 160])))
            if len(result) > 1000:
                raise Skip("oversized")
            if start + 160 >= len(words):
                break
    if not result:
        raise Skip("no_text" if kind == "pdf" else "empty")
    return result
