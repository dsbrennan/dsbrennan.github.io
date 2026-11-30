#!/usr/bin/env python3

import argparse
import html
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

import bibtexparser
from bibtexparser.bparser import BibTexParser
from jinja2 import Environment, FileSystemLoader, select_autoescape, StrictUndefined, UndefinedError
from markupsafe import Markup

ROOT = Path(__file__).resolve().parent

WARNINGS: list[str] = []


def warn(message: str) -> None:
    """Record a warning once; all warnings are printed at the end of the build."""
    if message not in WARNINGS:
        WARNINGS.append(message)


# Formatting is carried through the pipeline as private-use sentinel
# characters so that the text can be HTML-escaped safely afterwards.
_B_OPEN, _B_CLOSE = "\ue000", "\ue001"
_I_OPEN, _I_CLOSE = "\ue002", "\ue003"
_SUP_OPEN, _SUP_CLOSE = "\ue004", "\ue005"
_LBRACE, _RBRACE = "\ue006", "\ue007"
_SENTINEL_HTML = {
    _B_OPEN: "<strong>", _B_CLOSE: "</strong>",
    _I_OPEN: "<em>", _I_CLOSE: "</em>",
    _SUP_OPEN: "<sup>", _SUP_CLOSE: "</sup>",
    _LBRACE: "{", _RBRACE: "}",
}
_FORMAT_COMMANDS = {
    "textbf": (_B_OPEN, _B_CLOSE),
    "textit": (_I_OPEN, _I_CLOSE),
    "emph": (_I_OPEN, _I_CLOSE),
    "textsuperscript": (_SUP_OPEN, _SUP_CLOSE),
}

# Accent commands -> Unicode combining characters.
_ACCENTS = {
    "'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303",
    "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b",
    "c": "\u0327", "k": "\u0328", "r": "\u030a",
}
_SYMBOLS = {
    "ss": "ß", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å",
    "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ",
    "textendash": "–", "textemdash": "—", "pounds": "£", "euro": "€",
    "ldots": "…", "dots": "…",
}
_BASE = r"(\\[ij]|[A-Za-z])"
_RE_SYMBOL_ACCENT = re.compile(r"\\([`'^\"~=.])\s*(?:\{\s*" + _BASE + r"\s*\}|" + _BASE + ")")
_RE_LETTER_ACCENT = re.compile(r"\\([uvHckr])(?:\s*\{\s*" + _BASE + r"\s*\}|\s+([A-Za-z]))")
_RE_SYMBOL = re.compile(r"\\(" + "|".join(sorted(_SYMBOLS, key=len, reverse=True)) + r")(?![A-Za-z])(?:\{\})?")
_RE_FORMAT = re.compile(r"\\(" + "|".join(_FORMAT_COMMANDS) + r")\s*\{")
_RE_YEAR_RANGE = re.compile(r"\b(\d{4})\s*[-–]+\s*(\d{4}|[Pp]resent)\b")


def _accent(match: re.Match) -> str:
    """Regex callback: turn a matched accent command (e.g. \\'{a}) into the accented Unicode character."""
    accent = _ACCENTS[match.group(1)]
    base = next(g for g in match.groups()[1:] if g)
    base = {"\\i": "i", "\\j": "j"}.get(base, base)
    return unicodedata.normalize("NFC", base + accent)


def _apply_format_commands(text: str) -> str:
    """Replace \\textbf{...} etc. (with nested braces) by sentinels."""
    while match := _RE_FORMAT.search(text):
        depth, i = 1, match.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        if depth:  # unbalanced braces: leave the rest alone
            warn(f"Unbalanced braces after \\{match.group(1)} in: {text!r}")
            break
        opener, closer = _FORMAT_COMMANDS[match.group(1)]
        text = text[: match.start()] + opener + text[match.end(): i - 1] + closer + text[i:]
    return text


def latex_to_unicode(value) -> str:
    """Convert a LaTeX-ish string to Unicode text containing format sentinels."""
    text = str(value)
    text = re.sub(r"\\([&%_$#])", r"\1", text)
    text = text.replace("\\{", _LBRACE).replace("\\}", _RBRACE)
    text = _RE_SYMBOL_ACCENT.sub(_accent, text)
    text = _RE_LETTER_ACCENT.sub(_accent, text)
    text = _RE_SYMBOL.sub(lambda m: _SYMBOLS[m.group(1)], text)
    text = _apply_format_commands(text)
    # Superscripts: ^{nd}, ^th
    text = re.sub(r"\^\{([^{}]*)\}", _SUP_OPEN + r"\1" + _SUP_CLOSE, text)
    text = re.sub(r"\^([A-Za-z0-9]+)", _SUP_OPEN + r"\1" + _SUP_CLOSE, text)
    # Spacing and line breaks
    text = text.replace("\\\\", " ").replace("\\,", "\u202f").replace("\\ ", " ")
    text = text.replace("~", "\u00a0")
    # Dashes, then normalise year ranges ("2019 - 2024" -> "2019 – 2024")
    text = text.replace("---", "—").replace("--", "–")
    text = _RE_YEAR_RANGE.sub(r"\1 – \2", text)
    # Brace protection from BibTeX
    text = text.replace("{", "").replace("}", "")
    for command in re.findall(r"\\[A-Za-z]+", text):
        warn(f"Unknown LaTeX command {command} in: {value!r}")
    return re.sub(r"[ \t\r\n]+", " ", text).strip()


def tex(value) -> Markup:
    """Jinja filter: LaTeX/markup string -> safe HTML."""
    if value is None:
        return Markup("")
    text = html.escape(latex_to_unicode(value), quote=True)
    for sentinel, tag in _SENTINEL_HTML.items():
        text = text.replace(sentinel, tag)
    return Markup(text)


def plain(value) -> str:
    """LaTeX/markup string -> plain Unicode text (no formatting)."""
    text = latex_to_unicode(value or "")
    for sentinel, tag in _SENTINEL_HTML.items():
        text = text.replace(sentinel, tag if tag in "{}" else "")
    return text


# Publication kinds, in display order within a year. Labels and colours live in the templates.
PUB_KINDS = ["journal", "chapter", "conference", "preprint", "thesis"]
ENTRY_TYPES = {
    "article": "journal",
    "inproceedings": "conference", "conference": "conference", "proceedings": "conference",
    "inbook": "chapter", "incollection": "chapter",
    "phdthesis": "thesis", "mastersthesis": "thesis", "thesis": "thesis",
    "online": "preprint", "misc": "preprint", "unpublished": "preprint", "preprint": "preprint",
}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}
# Fields kept in the downloadable BibTeX (everything else, e.g. file, abstract, is dropped).
BIBTEX_FIELDS = [
    "author", "title", "journal", "booktitle", "editor", "school", "year", "month",
    "volume", "number", "pages", "edition", "publisher", "address", "doi", "url",
    "eprint", "eprinttype", "archiveprefix", "isbn", "issn",
]
TITLES = {"dr", "dr.", "prof", "prof.", "professor", "mr", "mrs", "ms", "miss", "mx", "sir"}


def split_top_level(text: str, separator: str) -> list[str]:
    """Split on a regex separator, ignoring separators inside braces."""
    parts, depth, last = [], 0, 0
    pattern = re.compile(separator)
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif depth == 0 and (m := pattern.match(text, i)):
            parts.append(text[last:i])
            last = i = m.end()
            continue
        i += 1
    parts.append(text[last:])
    return [p.strip() for p in parts if p.strip()]


def initials(first: str) -> str:
    """First names -> initials, keeping hyphenated names together: 'Jean-Pierre Luc' -> 'J.-P. L.'."""
    out = []
    for token in first.split():
        pieces = [p for p in token.split("-") if p]
        out.append("-".join(p[0] + "." for p in pieces))
    return " ".join(out)


def parse_name(raw: str) -> tuple[str, str]:
    """BibTeX name -> (first names, last name), both plain Unicode."""
    raw = raw.strip()
    if raw.startswith("{") and raw.endswith("}") and "," not in raw:
        return "", plain(raw)  # corporate author
    parts = split_top_level(raw, r",")
    if len(parts) >= 2:
        last, first = parts[0], parts[-1]
    else:
        words = split_top_level(raw, r"\s+")
        last, first = words[-1], " ".join(words[:-1])
    return plain(first), plain(last)


def name_initials(first: str) -> tuple[str, ...]:
    """Initials of the first and middle names, lower case: 'Daniel S.' -> ('d', 's')."""
    return tuple(piece[0].lower() for word in first.split() for piece in word.split("-") if piece)


def name_key(full_name: str) -> tuple[tuple[str, ...], str]:
    """'Dr Daniel Stephen Brennan' -> (('d', 's'), 'brennan'): all initials and the surname."""
    words = [w for w in plain(full_name).split() if w.lower() not in TITLES]
    return (name_initials(" ".join(words[:-1])), words[-1].lower()) if words else ((), "")


def is_person(author: dict, full_name: str) -> bool:
    """Jinja test: {% if author is person(profile.name) %}; surname and every initial must match."""
    return bool(author.get("last")) and (name_initials(author["first"]), author["last"].lower()) == name_key(full_name)


def parse_authors(raw: str) -> list[dict]:
    """BibTeX author field -> [{display, first, last}]; display is e.g. 'D. S. Brennan'."""
    authors = []
    for person in split_top_level(raw, r"\s+and\s+"):
        if person.lower() == "others":
            authors.append({"display": "et al.", "first": "", "last": ""})
            continue
        first, last = parse_name(person)
        display = f"{initials(first)} {last}".strip().replace(" ", "\u00a0")
        authors.append({"display": display, "first": first, "last": last})
    return authors


def classify(entry: dict) -> str | None:
    """Publication kind for a BibTeX entry (journal, chapter, conference, preprint, thesis), or None if unsupported."""
    entry_type = entry["ENTRYTYPE"].lower()
    venue = entry.get("journal", "")
    if entry.get("eprint") or entry.get("archiveprefix") or re.search(r"\b(arxiv|preprint)\b", venue, re.I):
        return "preprint"
    return ENTRY_TYPES.get(entry_type)


def status_of(entry: dict) -> str:
    """Publication status from the journal/booktitle text: under-review, in-preparation, accepted or published."""
    for field in ("journal", "booktitle"):
        venue = entry.get(field, "").strip()
        if re.match(r"submitted to\b", venue, re.I):
            return "under-review"
        if re.match(r"in preparation\b", venue, re.I):
            return "in-preparation"
        if re.match(r"accepted (in|to|for|by)\b", venue, re.I):
            return "accepted"
    return "published"


def venue_fields(entry: dict) -> dict:
    """Raw venue fields (LaTeX converted, "Accepted in" removed); the template lays them out."""
    def venue(field: str) -> Markup:
        """Venue text from one field, LaTeX converted and with any "Accepted in" prefix removed."""
        return tex(re.sub(r"^accepted (in|to|for|by)\s+", "", entry.get(field, ""), flags=re.I))

    return {
        "entry_type": entry["ENTRYTYPE"].lower(),
        "journal": venue("journal"),
        "booktitle": venue("booktitle"),
        "volume": plain(entry.get("volume", "")),
        "number": plain(entry.get("number", "")),
        "pages": plain(entry.get("pages", "")),
        "publisher": tex(entry.get("publisher", "")),
        "school": tex(entry.get("school", "")),
        "eprint": entry.get("eprint", ""),
        "archive": entry.get("archiveprefix", entry.get("eprinttype", "arXiv")),
    }


def bibtex_for(entry: dict) -> str:
    """Cleaned BibTeX for display: only BIBTEX_FIELDS, with any "Accepted in" prefix removed."""
    lines = [f"@{entry['ENTRYTYPE']}{{{entry['ID']},"]
    for field in BIBTEX_FIELDS:
        if entry.get(field):
            value = re.sub(r"^accepted (in|to|for|by)\s+", "", entry[field], flags=re.I) \
                if field in ("journal", "booktitle") else entry[field]
            lines.append(f"  {field} = {{{value}}},")
    lines.append("}")
    return "\n".join(lines)


def link_for(entry: dict) -> tuple[str, str] | None:
    """(url, label) for the entry's best link: DOI, then url, then arXiv eprint; None if there is none."""
    if entry.get("doi"):
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", entry["doi"].strip())
        return f"https://doi.org/{doi}", f"doi:{doi}"
    if entry.get("url"):
        return entry["url"], "Link"
    if entry.get("eprint") and "arxiv" in (entry.get("archiveprefix", "") + entry.get("eprinttype", "")).lower():
        return f"https://arxiv.org/abs/{entry['eprint']}", f"arXiv:{entry['eprint']}"
    return None


def load_publications(path: Path) -> dict:
    """Parse a Zotero / Better BibTeX export into the publications list used by the templates.

    Under-review and in-preparation entries are excluded (and reported). The rest are
    sorted newest first, then by month, kind and title, and grouped by year.
    Returns {"years": [{"year", "items"}], "types": [{"key", "count"}], "total", "excluded"}.
    """
    parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
    with path.open(encoding="utf-8") as handle:
        database = bibtexparser.load(handle, parser=parser)

    publications, excluded = [], []
    for entry in database.entries:
        entry = {k.lower() if k not in ("ID", "ENTRYTYPE") else k: v for k, v in entry.items()}
        status = status_of(entry)
        if status in ("under-review", "in-preparation"):
            excluded.append((entry["ID"], status))
            continue
        kind = classify(entry)
        if kind is None:
            warn(f"Skipping {entry['ID']}: unsupported entry type @{entry['ENTRYTYPE']}")
            continue
        if "file" in entry:
            warn(f"{entry['ID']} has a 'file' field (local path). It is not published, "
                 "but consider omitting it from the Zotero export.")
        year = entry.get("year", "").strip()
        month = MONTHS.get(entry.get("month", "").strip().lower(), 0)
        publications.append({
            "key": entry["ID"],
            "type": kind,
            "accepted": status == "accepted",
            "year": year,
            "title": tex(entry.get("title", "")),
            "authors": parse_authors(entry.get("author", "")),
            "venue": venue_fields(entry),
            "abstract": tex(entry["abstract"]) if entry.get("abstract") else None,
            "link": link_for(entry),
            "bibtex": bibtex_for(entry),
            "_sort": (-(int(year) if year.isdigit() else 0), -month, PUB_KINDS.index(kind),
                      plain(entry.get("title", "")).lower()),
        })

    publications.sort(key=lambda p: p["_sort"])
    years: list[dict] = []
    for pub in publications:
        label = pub["year"] or "Undated"
        if not years or years[-1]["year"] != label:
            years.append({"year": label, "items": []})
        years[-1]["items"].append(pub)

    counts = {k: sum(1 for p in publications if p["type"] == k) for k in PUB_KINDS}
    types = [{"key": k, "count": counts[k]} for k in PUB_KINDS if counts[k]]
    return {"years": years, "types": types, "total": len(publications), "excluded": excluded}


class ConfigError(Exception):
    """A problem in site.json; the build stops without writing anything."""


# Names the build itself provides to every template.
RESERVED = {"block", "blocks", "navigation", "build", "footer"}


def read_json(path: Path) -> dict:
    """Load a JSON file as UTF-8."""
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def slug(label: str) -> str:
    """URL anchor for a title: 'Research Visits' -> 'research-visits'."""
    return re.sub(r"[^a-z0-9]+", "-", plain(label).lower()).strip("-") or "block"


def load_data(path: Path):
    """Parse a data file by extension: .json as-is, .bib as a publications list."""
    return read_json(path) if path.suffix == ".json" else load_publications(path)


def load_config(config_path: Path) -> tuple[str, dict[str, Path], list[dict], str]:
    """Read site.json -> (page template, global data files by variable name, block specs, footer).

    "template": the top-level page template, which renders every block.
    "data": ["data/profile.json", ...] registers each file as a template-wide
    variable named after the file (profile.json -> {{ profile }}).
    "blocks": [{"title"?, "data", "template"}, ...] are rendered in order.
    "footer": a Jinja string rendered with the same variables as the templates.
    All paths, including templates, are relative to the repository root.
    Raises ConfigError listing every problem found.
    """
    config = read_json(config_path)
    errors, blocks, seen_ids = [], [], {"top", "main"}

    def template_name(rel, owner: str) -> str | None:
        """Validate a template path; return it as a Jinja template name (relative to the repository root)."""
        path = ROOT / rel if rel else None
        if not rel:
            errors.append(f"{owner}: needs a 'template'")
        elif not path.is_file():
            errors.append(f"{owner}: template not found: {rel}")
        elif ROOT not in path.resolve().parents:
            errors.append(f"{owner}: template must be inside the repository: {rel}")
        else:
            return path.resolve().relative_to(ROOT).as_posix()
        return None

    page_template = template_name(config.get("template"), "site")

    globals_: dict[str, Path] = {}
    for rel in config.get("data", []):
        path, name = ROOT / rel, Path(rel).stem
        if not path.is_file():
            errors.append(f"data: file not found: {rel}")
        elif path.suffix not in (".json", ".bib"):
            errors.append(f"data: unsupported type {path.suffix!r} (use .json or .bib): {rel}")
        elif not name.isidentifier():
            errors.append(f"data: {rel} can't be a template variable; rename it (letters, digits, _)")
        elif name in RESERVED:
            errors.append(f"data: {rel} would shadow the built-in variable '{name}'; rename it")
        elif name in globals_:
            errors.append(f"data: {rel} and {globals_[name].relative_to(ROOT)} would both be '{name}'")
        else:
            globals_[name] = path

    for position, item in enumerate(config.get("blocks", []), start=1):
        name = item.get("title") or f"block {position}"
        error_count = len(errors)
        data_rel = item.get("data")
        data_path = ROOT / data_rel if data_rel else None
        if not data_rel:
            errors.append(f"{name}: needs a 'data' file")
        elif not data_path.is_file():
            errors.append(f"{name}: data file not found: {data_rel}")
        elif data_path.suffix not in (".json", ".bib"):
            errors.append(f"{name}: unsupported data type {data_path.suffix!r} (use .json or .bib)")
        template = template_name(item.get("template"), name)
        if len(errors) > error_count:
            continue

        title = item.get("title")
        anchor = base = slug(title) if title else f"block-{position}"
        counter = 2
        while anchor in seen_ids:
            anchor, counter = f"{base}-{counter}", counter + 1
        seen_ids.add(anchor)
        blocks.append({
            "id": anchor,
            "title": title,
            "data_path": data_path,
            "template": template,
        })

    footer = config.get("footer", "")
    if not isinstance(footer, str):
        errors.append("footer must be a string")
    if errors:
        raise ConfigError("\n  ".join([f"problems in {config_path.name}:"] + errors))
    return page_template, globals_, blocks, footer


def icon(name: str) -> Markup:
    """Bootstrap Icons (font, loaded from the CDN)."""
    return Markup('<i class="bi bi-{}" aria-hidden="true"></i>').format(name)


def is_url(value) -> bool:
    """Jinja test: {% if value is url %} for http(s) links."""
    return isinstance(value, str) and re.match(r"https?://", value) is not None


def pretty_url(value: str) -> str:
    """Jinja filter: shorten a URL for display, dropping the scheme, www. and github.com/."""
    return re.sub(r"^https?://(www\.)?(github\.com/)?", "", value).rstrip("/")


def check_images(name: str, value) -> None:
    """Warn when a global data file points at an image that does not exist."""
    if isinstance(value, dict) and value.get("image") and not (ROOT / value["image"]).is_file():
        warn(f"{name}.image not found: {value['image']}")


def build(config_path: Path, out_path: Path) -> int:
    """Build the page described by config_path and write it to out_path.

    Validates the config, parses every data file once, renders the footer and the
    page template with the global data and blocks, then prints a summary.
    Returns the process exit code: 0 on success, 1 if nothing was written.
    """
    try:
        page_template, global_paths, blocks, footer_source = load_config(config_path)
    except ConfigError as error:
        print(f"error: {error}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1

    cache: dict[Path, object] = {}

    def data_for(path: Path):
        """Parse a data file, reusing the result if another block or global already loaded it."""
        if path not in cache:
            cache[path] = load_data(path)
        return cache[path]

    global_data = {name: data_for(path) for name, path in global_paths.items()}
    for name, value in global_data.items():
        check_images(name, value)
    for block in blocks:
        block["data"] = data_for(block["data_path"])

    env = Environment(
        loader=FileSystemLoader(ROOT),
        autoescape=select_autoescape(["html"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(tex=tex, plain=plain, pretty_url=pretty_url)
    env.tests.update(url=is_url, person=is_person)
    env.globals.update(icon=icon)

    today = date.today()
    context = {
        **global_data,
        "blocks": blocks,
        "navigation": [b for b in blocks if b["title"]],
        "build": {"date": f"{today.day} {today:%B %Y}", "year": today.year, "iso": today.isoformat()},
    }
    try:
        # Values are escaped while rendering; mark the result safe so base.html does not escape it twice.
        context["footer"] = Markup(env.from_string(footer_source).render(**context))
        page = env.get_template(page_template).render(**context)
    except UndefinedError as error:
        print(f"error: a template used an undefined value: {error.message}", file=sys.stderr)
        print("Is the data file that provides it listed in site.json (or misspelt in the footer)? Nothing was written.", file=sys.stderr)
        return 1

    out_path.write_text(page, encoding="utf-8")

    print(f"Built {out_path} from {page_template}")
    print("  globals: " + ", ".join(f"{{{{ {n} }}}} <- {p.relative_to(ROOT)}" for n, p in global_paths.items()))
    for block in blocks:
        nav = f"nav '{block['title']}'" if block["title"] else "no nav"
        print(f"  #{block['id']:<14} {block['template']:<28} {block['data_path'].relative_to(ROOT)}  ({nav})")
    for path, data in cache.items():
        if path.suffix == ".bib":
            summary = ", ".join(f"{t['count']} {t['key']}" for t in data["types"])
            print(f"  {path.relative_to(ROOT)}: {data['total']} publications ({summary})")
            for key, status in data["excluded"]:
                print(f"    excluded {key} ({status.replace('-', ' ')})")
    for message in WARNINGS:
        print(f"warning: {message}", file=sys.stderr)
    return 0


def main() -> int:
    """Command-line entry point: build.py --config site.json [--out index.html]."""
    parser = argparse.ArgumentParser(description="Build the static CV site from a site config.")
    parser.add_argument("--config", required=True, type=Path, help="site config, e.g. site.json")
    parser.add_argument("--out", default="index.html", type=Path, help="output HTML file (default: index.html)")
    args = parser.parse_args()
    return build(args.config.resolve(), args.out)


if __name__ == "__main__":
    sys.exit(main())
