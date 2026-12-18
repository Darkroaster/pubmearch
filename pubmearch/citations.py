"""Write UTF-8 RIS, BibTeX or analyzer-compatible JSON from library records."""

import hashlib
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4


def _line(value):
    return " ".join(str(value or "").split())


def _names(row):
    # Older JSON files have only display names. Do not guess where a surname ends.
    return row.get("author_names") or [[name, ""] for name in row.get("authors", [])]


def _year(row):
    match = re.match(r"^(\d{4})\b", _line(row.get("publication_date")))
    return match[1] if match else ""


def _url(row):
    if row.get("pmid"):
        return f"https://pubmed.ncbi.nlm.nih.gov/{row['pmid']}/"
    return f"https://doi.org/{row['doi']}"


def ris(row):
    tags = [("TY", "JOUR"), ("TI", row.get("title"))]
    for family, given in _names(row):
        tags.append(("AU", f"{family}, {given}" if given else f"{family},"))
    tags.extend(
        [
            ("JF", row.get("journal")),
            ("PY", _year(row)),
            ("VL", row.get("volume")),
            ("IS", row.get("issue")),
        ]
    )
    start, _, end = _line(row.get("pages")).partition("-")
    tags.extend(
        [
            ("SP", start),
            ("EP", end),
            ("DO", row.get("doi")),
            ("UR", _url(row)),
            ("AB", row.get("abstract")),
        ]
    )
    if row.get("pmid"):
        tags.extend([("DB", "PubMed"), ("AN", row["pmid"]), ("N1", f"PMID: {row['pmid']}")])
    tags.extend(("KW", keyword) for keyword in row.get("keywords", []))
    lines = [f"{tag}  - {_line(value)}" for tag, value in tags if _line(value)]
    return "\n".join(lines) + "\nER  - \n\n"


_ESCAPE = str.maketrans(
    {
        **{c: "\\" + c for c in "{}%$&#_"},
        "\\": r"\textbackslash{}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
)


def _tex(value):
    return _line(value).translate(_ESCAPE)


def bibtex(row):
    key = (
        "pmid" + row["pmid"]
        if row.get("pmid")
        else "doi" + hashlib.sha256(row["doi"].encode()).hexdigest()[:16]
    )
    fields = {
        "title": row.get("title"),
        "journal": row.get("journal"),
        "year": _year(row),
        "volume": row.get("volume"),
        "number": row.get("issue"),
        "pages": re.sub(r"(?<!-)-(?!-)", "--", _line(row.get("pages"))),
        "doi": row.get("doi"),
        "pmid": row.get("pmid"),
        "url": _url(row),
        "abstract": row.get("abstract"),
        "keywords": ", ".join(row.get("keywords", [])),
    }
    values = {name: _tex(value) for name, value in fields.items() if _line(value)}
    names = [
        f"{_tex(family)}, {_tex(given)}" if given else "{" + _tex(family) + "}"
        for family, given in _names(row)
    ]
    if names:
        values["author"] = " and ".join(names)
    body = ",\n".join(f"  {name} = {{{value}}}" for name, value in values.items())
    return f"@article{{{key},\n{body}\n}}\n\n"


def export(library, directory: Path, format: str, run_id=None, new_only=False):
    extensions = {"ris": "ris", "bibtex": "bib", "json": "json"}
    if format not in extensions:
        raise ValueError("Choose ris, bibtex or json")
    directory.mkdir(parents=True, exist_ok=True)
    out = directory / f"library_{uuid4().hex}.{extensions[format]}"
    count = 0
    temp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False)
    try:
        with temp:
            if format == "json":
                temp.write('{"articles":[')
            for row in library.records(run_id, new_only):
                if format == "json":
                    if count:
                        temp.write(",")
                    json.dump(row, temp, ensure_ascii=False)
                else:
                    temp.write(ris(row) if format == "ris" else bibtex(row))
                count += 1
            if format == "json":
                temp.write('],"metadata":')
                metadata = {"article_count": count, "run_id": run_id, "new_only": new_only}
                if run_id is not None:
                    source = library.run_info(run_id)
                    metadata["source_run"] = source
                    if not new_only and source["truncated"]:
                        metadata.update(total_hits=source["total_hits"], truncated=True)
                json.dump(metadata, temp, ensure_ascii=False)
                temp.write("}\n")
        if count:
            Path(temp.name).replace(out)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return {"filename": out.name if count else None, "article_count": count, "format": format}
