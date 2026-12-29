"""Extract text from the raw sources and split it into structure-aware chunks.

The rules PDFs use a flat, numbered-rule scheme (e.g. "107.3. Facedown Zones"),
similar to Magic: The Gathering's comprehensive rules -- every rule, at every
nesting depth, is identified by a dotted number. We chunk on *top-level*
numbers only (e.g. "107." not "107.3.") so that a rule and all of its
sub-clauses stay together in one chunk.

The tricky part: the document also cites other rules inline (e.g. "See rule
318. Cleanups for more information."), which is textually indistinguishable
from a real header once the PDF's line breaks are collapsed. We filter these
out by checking the word immediately before a number match -- cross-references
are consistently preceded by "rule", "see", "cr" (Core Rules abbreviation, used
in the Tournament Rules doc), or "section".
"""

import bisect
import hashlib
import json
import os
import re
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

DATA_RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
DATA_PROCESSED = Path(__file__).resolve().parent.parent / "data" / "processed"
PARSER_VERSION = "2"
MIN_SOURCE_CHUNKS = {"core_rules": 300, "tournament_rules": 40, "rules_hub": 1}
MAX_CHUNK_CHARS = 25_000
MAX_SOURCE_GROWTH = 1.5

TOP_LEVEL_RULE = re.compile(r"(?:^|(?<=\s))(\d{3})\.(?=\s|$)")
CROSS_REFERENCE_LEAD_INS = {"rule", "see", "cr", "section"}
CROSS_REFERENCE_LEAD_IN_PHRASES = {
    "listed in",
    "described in",
    "specified in",
    "covered in",
    "detailed in",
    "outlined in",
    "defined in",
    "referenced in",
    "found in",
    "explained in",
    "noted in",
}


def load_pdf_pages(path: Path) -> list[str]:
    reader = PdfReader(str(path))
    return [page.extract_text() or "" for page in reader.pages]


def flatten_with_page_offsets(pages: list[str]) -> tuple[str, list[int]]:
    """Join all pages into one whitespace-normalized string.

    Returns the flattened text plus a list of the character offset each page
    starts at, so a later chunk boundary can be mapped back to a page number.
    """
    flat_parts = []
    page_offsets = []
    offset = 0
    for page_text in pages:
        normalized = re.sub(r"\s+", " ", page_text).strip()
        page_offsets.append(offset)
        flat_parts.append(normalized)
        offset += len(normalized) + 1  # +1 for the joining space
    return " ".join(flat_parts), page_offsets


def page_for_offset(offset: int, page_offsets: list[int]) -> int:
    return bisect.bisect_right(page_offsets, offset) - 1


def is_real_header(flat: str, match: re.Match) -> bool:
    # Note: "rules" (plural) is deliberately NOT in the exclude set -- it shows up
    # right before real headers too (e.g. "...Golden and Silver Rules 001. Golden
    # Rule", "...is defined in the Core Rules. 204. Competition Roles:"), so
    # filtering on it drops real headers. Verified by sampling every match in both
    # PDFs preceded by "rule"/"rules"/"section"/"cr" before picking this set.
    before = flat[max(0, match.start() - 30) : match.start()].strip()
    words = [w.strip(".,;:()") for w in before.split(" ") if w]
    if not words:
        return True
    if words[-1].lower() in CROSS_REFERENCE_LEAD_INS:
        return False
    if len(words) >= 2 and " ".join(words[-2:]).lower() in CROSS_REFERENCE_LEAD_IN_PHRASES:
        return False
    return True


def make_title(chunk_text: str, rule_number: str | None) -> str:
    body = chunk_text
    if rule_number:
        body = body[len(rule_number) :].strip()
    sentence_end = body.find(". ")
    title = body[:sentence_end] if 0 < sentence_end <= 80 else body[:80]
    return title.strip().rstrip(".")


def chunk_rules_pdf(path: Path, source_name: str) -> list[dict]:
    pages = load_pdf_pages(path)
    if not pages or not any(page.strip() for page in pages):
        raise ValueError(f"{source_name} PDF has no extractable text")
    flat, page_offsets = flatten_with_page_offsets(pages)

    boundaries = [m for m in TOP_LEVEL_RULE.finditer(flat) if is_real_header(flat, m)]

    chunks = []
    if boundaries and boundaries[0].start() > 0:
        front_matter = flat[: boundaries[0].start()].strip()
        if front_matter:
            chunks.append(
                {
                    "source": source_name,
                    "rule_number": None,
                    "section_title": "Front Matter",
                    "page": page_for_offset(0, page_offsets),
                    "text": front_matter,
                }
            )

    for i, match in enumerate(boundaries):
        start = match.start()
        end = boundaries[i + 1].start() if i + 1 < len(boundaries) else len(flat)
        text = flat[start:end].strip()
        rule_number = match.group(1) + "."
        chunks.append(
            {
                "source": source_name,
                "rule_number": rule_number,
                "section_title": make_title(text, rule_number),
                "page": page_for_offset(start, page_offsets),
                "text": text,
            }
        )

    return chunks


def validate_chunks(chunks: list[dict], previous: list[dict] | None = None) -> dict:
    """Block empty, duplicated, implausibly long, or sharply incomplete extraction."""
    counts = {source: sum(c["source"] == source for c in chunks) for source in MIN_SOURCE_CHUNKS}
    old_counts = {
        source: sum(c["source"] == source for c in previous or []) for source in MIN_SOURCE_CHUNKS
    }
    for source, count in counts.items():
        floor = max(MIN_SOURCE_CHUNKS[source], int(old_counts[source] * 0.7))
        if count < floor:
            raise ValueError(f"{source} extraction has {count} chunks; minimum {floor}")
        if old_counts[source] >= 10 and count > old_counts[source] * MAX_SOURCE_GROWTH:
            raise ValueError(
                f"{source} extraction grew from {old_counts[source]} to {count} chunks"
            )
    ids = [c["id"] for c in chunks]
    rule_ids = [(c["source"], c["rule_number"]) for c in chunks if c["rule_number"]]
    if len(ids) != len(set(ids)) or len(rule_ids) != len(set(rule_ids)):
        raise ValueError("Duplicate chunk or rule IDs")
    for chunk in chunks:
        if not chunk["text"].strip() or len(chunk["text"]) > MAX_CHUNK_CHARS:
            raise ValueError(f"Empty or unusually long chunk: {chunk['id']}")
        if chunk["source"] != "rules_hub" and (
            not isinstance(chunk["page"], int) or chunk["page"] < 0
        ):
            raise ValueError(f"Missing PDF page for {chunk['id']}")
    return counts


def extraction_report(chunks: list[dict], manifest: dict) -> dict:
    """Record per-source extraction size and the source version used."""
    return {
        "parser_version": PARSER_VERSION,
        "sources": {
            source: {
                "source_sha256": manifest[source]["sha256"],
                "chunks": sum(c["source"] == source for c in chunks),
                "numbered_rules": sum(
                    c["source"] == source and bool(c["rule_number"]) for c in chunks
                ),
                "text_chars": sum(len(c["text"]) for c in chunks if c["source"] == source),
            }
            for source in MIN_SOURCE_CHUNKS
        },
    }


def attach_provenance(chunks: list[dict], manifest: dict) -> None:
    """Attach stable logical and content-version identifiers to each chunk."""
    for chunk in chunks:
        source = chunk["source"]
        record = manifest.get(source, {})
        if not record.get("url") or not record.get("sha256") or not record.get("fetched_at"):
            raise ValueError(f"Missing source provenance for {source}")
        digest = hashlib.sha256(chunk["text"].encode("utf-8")).hexdigest()
        chunk.update(
            content_sha256=digest,
            versioned_id=f"{chunk['id']}@{digest[:16]}",
            source_url=record["url"],
            source_sha256=record["sha256"],
            source_fetched_at=record["fetched_at"],
            parser_version=PARSER_VERSION,
        )


def chunk_hub_page(path: Path, source_name: str) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=100)
    pieces = splitter.split_text(text)
    return [
        {
            "source": source_name,
            "rule_number": None,
            "section_title": None,
            "page": None,
            "text": piece,
        }
        for piece in pieces
    ]


def main() -> None:
    DATA_PROCESSED.mkdir(parents=True, exist_ok=True)

    all_chunks = []
    all_chunks += chunk_rules_pdf(DATA_RAW / "core_rules.pdf", "core_rules")
    all_chunks += chunk_rules_pdf(DATA_RAW / "tournament_rules.pdf", "tournament_rules")
    all_chunks += chunk_hub_page(DATA_RAW / "rules_hub.txt", "rules_hub")

    for i, chunk in enumerate(all_chunks):
        chunk["id"] = f"{chunk['source']}-{i}"

    out_path = DATA_PROCESSED / "chunks.json"
    previous = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else []
    counts = validate_chunks(all_chunks, previous)
    manifest = json.loads((DATA_RAW / "manifest.json").read_text(encoding="utf-8"))
    attach_provenance(all_chunks, manifest)
    report = extraction_report(all_chunks, manifest)
    temporary = out_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(all_chunks, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, out_path)
    report_path = DATA_PROCESSED / "extraction_report.json"
    temporary = report_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, report_path)

    print(f"Wrote {len(all_chunks)} chunks to {out_path}")
    for source, count in counts.items():
        print(f"  {source}: {count} chunks")


if __name__ == "__main__":
    main()
