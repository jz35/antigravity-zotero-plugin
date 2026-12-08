"""BibTeX entry formatting and citation key generation."""

from __future__ import annotations

import re
from typing import Any

BIB_TYPE_MAP = {
    "journalArticle": "article",
    "conferencePaper": "inproceedings",
    "book": "book",
    "bookSection": "incollection",
    "thesis": "phdthesis",
    "report": "techreport",
    "preprint": "article",
}

_STOP_WORDS = {"with", "from", "that", "this", "into", "towards", "toward", "using", "based"}


def sanitize_citekey(raw: str) -> str:
    """Normalize a citation key so it is safe for both BibTeX and filenames."""
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", raw.strip()).strip("._-")
    return cleaned or "paper"


def get_or_make_citekey(item: dict[str, Any], used_keys: set[str] | None = None) -> str:
    """Return Better BibTeX Citation Key if present, else generate author+year+word key."""
    fields = item.get("allFields") or {}
    cite_key: str | None = None
    extra = fields.get("extra", "")
    m = re.search(r"Citation Key:\s*([^\s\n]+)", extra)
    if m:
        cite_key = sanitize_citekey(m.group(1))

    if not cite_key:
        creators = item.get("creatorsDetailed") or []
        first_last = "anon"
        if creators:
            raw_last = creators[0].get("lastName") or creators[0].get("name") or "anon"
            first_last = re.sub(r"[^a-zA-Z0-9]", "", raw_last).lower() or "paper"
        elif item.get("authors"):
            raw_author = str(item["authors"][0]).strip()
            last_part = raw_author.split()[-1] if raw_author else "anon"
            first_last = re.sub(r"[^a-zA-Z0-9]", "", last_part).lower() or "paper"
        year = item.get("year") or "nd"
        words = re.findall(r"[a-zA-Z0-9]{4,}", item.get("title") or "")
        first_word = next((w.lower() for w in words if w.lower() not in _STOP_WORDS), "work")
        cite_key = f"{first_last}{year}{first_word}"

    if used_keys is not None:
        base_key = cite_key
        suffix = ord("a")
        while cite_key in used_keys:
            cite_key = f"{base_key}{chr(suffix)}"
            suffix += 1
        used_keys.add(cite_key)

    return cite_key


def make_bibtex_entry(item: dict[str, Any], used_keys: set[str]) -> str:
    fields = item.get("allFields") or {}
    itype = item.get("itemType", "misc")
    bib_type = BIB_TYPE_MAP.get(itype, "misc")
    cite_key = get_or_make_citekey(item, used_keys)

    def esc(v: str) -> str:
        return v.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")

    creators = item.get("creatorsDetailed") or []
    authors = [c for c in creators if c.get("creatorType") == "author"] or creators
    author_str = " and ".join(
        f"{c['lastName']}, {c['firstName']}" if c.get("firstName") and c.get("lastName") else c["name"]
        for c in authors
    )

    bib_fields: list[tuple[str, str | None]] = [
        ("title", f"{{{esc(item.get('title') or '')}}}"),
        ("author", esc(author_str) if author_str else None),
        ("year", item.get("year")),
    ]
    if bib_type == "inproceedings":
        bib_fields.append(("booktitle", esc(fields.get("proceedingsTitle") or fields.get("publicationTitle") or "")))
    elif itype == "preprint":
        journal_val = fields.get("repository") or (f"arXiv preprint {item['arxivID']}" if item.get("arxivID") else "Preprint")
        bib_fields.append(("journal", esc(journal_val)))
        if item.get("arxivID"):
            bib_fields.append(("eprint", esc(item["arxivID"].replace("arXiv:", ""))))
            bib_fields.append(("archivePrefix", "arXiv"))
    else:
        if fields.get("publicationTitle"):
            bib_fields.append(("journal", esc(fields["publicationTitle"])))

    for z_key, b_key in (
        ("volume", "volume"),
        ("issue", "number"),
        ("pages", "pages"),
        ("publisher", "publisher"),
        ("DOI", "doi"),
        ("url", "url"),
    ):
        if fields.get(z_key):
            bib_fields.append((b_key, esc(fields[z_key])))

    lines = [f"@{bib_type}{{{cite_key},"]
    for k, v in bib_fields:
        if v:
            lines.append(f"  {k} = {{{v}}},")
    lines.append("}")
    return "\n".join(lines)
