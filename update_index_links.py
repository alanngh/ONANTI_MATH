#!/usr/bin/env python3
"""Refresh the Yachay Calculus catalog in index.html.

Scans the repository for simulation pages and rewrites the block between
``<!-- AUTO-CATALOG-START -->`` and ``<!-- AUTO-CATALOG-END -->``, grouping
pages by the folder they live in.

Names always come from the file tree and the pages themselves, so a rename is
picked up the next time the script runs:

  * A simulation's name is its ``<title>`` (falling back to the first ``<h1>``,
    then the humanised filename).
  * A class's name is its folder name (the root ``index.html`` is "Standalone").

Other metadata is optional — sensible fallbacks are used:
  * ``<meta name="description">`` / ``<meta name="keywords">`` inside a page.
  * ``<page-name>.json`` next to a page, e.g. ``simulations/limits.json``.
    The sidecar supplies ``description`` and ``tags``. A ``title`` here is
    ignored for naming (the page's ``<title>`` wins) but one that disagrees
    triggers a warning.
  * ``_collection.json`` inside a folder to describe that collection:
        {"description": "Course demos...", "order": 1}
    ``title`` is ignored for naming (the folder name wins) but one that
    disagrees triggers a warning.

Warnings are printed to stderr for drift the script cannot fix on its own: a
name that disagrees across a page's ``<title>``, ``<h1>`` and sidecar, a
sidecar with no page beside it, or a collection title that disagrees with its
folder name.

Directories whose name starts with ``.`` or ``_`` are ignored, as are
files whose name starts with ``_`` and the root ``index.html`` itself.
A folder is still listed as a class when it has no pages yet, as long as it
is an immediate sub-folder of the repo (so a course can be announced before
its first simulator) or carries a ``_collection.json``. Folders that hold
unrelated files but no pages are not listed.

``AUTO-UPDATED`` records the last content change, not the last run: the
timestamp only moves when the catalog or the counts actually differ, so
``--check`` stays meaningful the day after a build.

Usage:
    python3 update_index_links.py          # rewrite index.html
    python3 update_index_links.py --check  # exit 1 if index.html is stale
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from datetime import date
from html import escape
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INDEX_FILE = ROOT / "index.html"

CATALOG_START = "<!-- AUTO-CATALOG-START -->"
CATALOG_END = "<!-- AUTO-CATALOG-END -->"
SIM_COUNT_START = "<!-- AUTO-SIM-COUNT -->"
SIM_COUNT_END = "<!-- /AUTO-SIM-COUNT -->"
COLLECTION_COUNT_START = "<!-- AUTO-COLLECTION-COUNT -->"
COLLECTION_COUNT_END = "<!-- /AUTO-COLLECTION-COUNT -->"
UPDATED_START = "<!-- AUTO-UPDATED -->"
UPDATED_END = "<!-- /AUTO-UPDATED -->"

# Directories that are never classes, even when they sit at the repo root.
SKIP_DIR_NAMES = {"node_modules", "venv"}

ROOT_COLLECTION = {
    "title": "Standalone",
    "description": "Single-page experiments that live at the root of the lab.",
}
FALLBACK_DESCRIPTION = "An interactive mathematics simulation — open the page to explore."


# --------------------------------------------------------------------------
# Page metadata
# --------------------------------------------------------------------------
class PageHeadParser(HTMLParser):
    """Collect <title>, the first <h1>, and meta description/keywords."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.h1_parts: list[str] = []
        self.in_h1 = False
        self._h1_done = False
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self.in_title = True
        elif tag == "h1" and not self._h1_done:
            self.in_h1 = True
        elif tag == "meta":
            data = {key.lower(): (value or "") for key, value in attrs}
            name = data.get("name", "").lower()
            if name in {"description", "keywords"} and "content" in data:
                self.meta.setdefault(name, data["content"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        elif tag == "h1" and self.in_h1:
            self.in_h1 = False
            self._h1_done = True

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        elif self.in_h1:
            self.h1_parts.append(data)


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def humanize(text: str) -> str:
    return " ".join(part for part in re.split(r"[-_\s]+", text) if part).title()


def is_ignored_name(name: str) -> bool:
    return name.startswith(".") or name.startswith("_")


def read_sidecar(html_file: Path) -> dict:
    sidecar = html_file.with_suffix(".json")
    if not sidecar.is_file():
        return {}
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def _name_key(value: str) -> str:
    """Compare names ignoring case, spacing and punctuation-only differences."""
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def read_page(html_file: Path) -> tuple[str, str, list[str]]:
    """Return (title, description, tags) for a simulation page.

    The title always reflects the page itself (its ``<title>``), never a
    sidecar, so renaming a page updates the catalog on the next run. The
    sidecar still supplies description and tags.
    """
    try:
        source = html_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        source = ""
    parser = PageHeadParser()
    try:
        parser.feed(source)
    except Exception:  # malformed HTML should never break the generator
        pass

    sidecar = read_sidecar(html_file)

    page_title = clean_text(" ".join(parser.title_parts))
    page_h1 = clean_text(" ".join(parser.h1_parts))
    title = page_title or page_h1 or humanize(html_file.stem)

    sidecar_title = clean_text(str(sidecar.get("title") or ""))
    if sidecar_title and _name_key(sidecar_title) != _name_key(title):
        _warn(
            f"{html_file.relative_to(ROOT).as_posix()}: sidecar title "
            f'"{sidecar_title}" is ignored — the page <title> "{title}" wins. '
            "Remove the sidecar title or match it."
        )
    # ``<title>`` (Title Case) and ``<h1>`` (sentence case) legitimately differ
    # in casing across the site, so only warn when the wording itself differs.
    if page_title and page_h1 and _name_key(page_title) != _name_key(page_h1):
        _warn(
            f"{html_file.relative_to(ROOT).as_posix()}: <title> \"{page_title}\" "
            f'and <h1> "{page_h1}" disagree; the <title> is used.'
        )

    description = clean_text(str(sidecar.get("description") or ""))
    if not description:
        description = clean_text(parser.meta.get("description", ""))

    raw_tags = sidecar.get("tags") or parser.meta.get("keywords", "")
    if isinstance(raw_tags, str):
        raw_tags = re.split(r"[,;]", raw_tags)
    tags: list[str] = []
    seen: set[str] = set()
    for tag in raw_tags if isinstance(raw_tags, list) else []:
        value = clean_text(str(tag))
        key = value.lower()
        if value and key not in seen:
            seen.add(key)
            tags.append(value)

    return title, description, tags


# --------------------------------------------------------------------------
# Collections
# --------------------------------------------------------------------------
def visible_html_files() -> list[Path]:
    """Every page the catalog should list, sorted by path."""
    pages = []
    index_resolved = INDEX_FILE.resolve()
    for path in ROOT.rglob("*.html"):
        relative = path.relative_to(ROOT)
        if any(
            is_ignored_name(part) or part in SKIP_DIR_NAMES
            for part in relative.parts[:-1]
        ):
            continue
        if is_ignored_name(relative.name):
            continue
        if path.resolve() == index_resolved:
            continue
        pages.append(path)
    return sorted(pages, key=lambda item: item.relative_to(ROOT).as_posix().lower())


def collection_key(html_file: Path) -> Path:
    """Directory that groups a page; ``.`` means the root collection."""
    return html_file.relative_to(ROOT).parent


def is_visibly_empty(folder: Path) -> bool:
    """True when a folder holds nothing but dot-files (e.g. ``.DS_Store``)."""
    try:
        return not any(not is_ignored_name(child.name) for child in folder.iterdir())
    except OSError:
        return False


def collection_directories(pages: list[Path]) -> set[Path]:
    """Every folder that should appear as a class."""
    folders = {collection_key(page) for page in pages}

    # An immediate sub-folder of the repo is a class when it is empty (a
    # course announced before its first page) or declares itself with a
    # _collection.json. A folder of unrelated assets stays out.
    for child in ROOT.iterdir():
        if not child.is_dir() or is_ignored_name(child.name) or child.name in SKIP_DIR_NAMES:
            continue
        folder = child.relative_to(ROOT)
        if folder in folders:
            continue
        if is_visibly_empty(child) or (child / "_collection.json").is_file():
            folders.add(folder)

    # A nested folder that carries _collection.json is a class too. The root
    # is handled by ROOT_COLLECTION and only appears when it holds pages.
    for sidecar in ROOT.rglob("_collection.json"):
        relative = sidecar.relative_to(ROOT)
        if len(relative.parts) < 2:
            continue
        if any(
            is_ignored_name(part) or part in SKIP_DIR_NAMES
            for part in relative.parts[:-1]
        ):
            continue
        folders.add(sidecar.parent.relative_to(ROOT))

    # A sidecar with no page beside it is almost always a rename that left
    # the old metadata behind. It is harmless but usually worth cleaning up.
    for sidecar in ROOT.rglob("*.json"):
        if sidecar.name in {"_collection.json", "package.json"}:
            continue
        relative = sidecar.relative_to(ROOT)
        if any(
            is_ignored_name(part) or part in SKIP_DIR_NAMES
            for part in relative.parts[:-1]
        ):
            continue
        if not sidecar.with_suffix(".html").is_file():
            _warn(
                f"{relative.as_posix()}: sidecar has no matching .html page; "
                "rename it alongside the page or delete it."
            )

    return folders


def folder_metadata(folder: Path) -> dict:
    """Title, description and order for a collection folder.

    The title is always the folder name, so renaming a folder renames its
    class on the next run. ``_collection.json`` only supplies the description
    and the order; a ``title`` there is ignored but warned about.
    """
    if folder == Path("."):
        return dict(ROOT_COLLECTION, order=-1)
    data: dict = {}
    sidecar = ROOT / folder / "_collection.json"
    if sidecar.is_file():
        try:
            loaded = json.loads(sidecar.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}

    title = folder.name
    declared_title = clean_text(str(data.get("title") or ""))
    if declared_title and declared_title != title:
        _warn(
            f"{folder.as_posix()}/_collection.json: title \"{declared_title}\" "
            f'is ignored — the folder name "{title}" wins. Remove it or rename '
            "the folder."
        )

    description = clean_text(str(data.get("description") or ""))
    if not description:
        description = f"Simulations grouped in the {folder.name} folder."
    try:
        order = int(data.get("order", 0))
    except (TypeError, ValueError):
        order = 0
    return {"title": title, "description": description, "order": order}


def collection_anchor(folder: Path) -> str:
    return "." if folder == Path(".") else folder.as_posix()


# --------------------------------------------------------------------------
# Markup
# --------------------------------------------------------------------------
def card_html(
    html_file: Path, number: int, page_info: tuple[str, str, list[str]]
) -> str:
    relative_url = html_file.relative_to(ROOT).as_posix()
    title, description, tags = page_info
    description = description or FALLBACK_DESCRIPTION
    tag_markup = "".join(
        f'<span class="tag">{escape(tag)}</span>' for tag in tags
    )
    tag_row = (
        f'\n    <span class="sim-tags">{tag_markup}</span>' if tag_markup else ""
    )
    tag_data = escape("|".join(tags), quote=True)
    search_data = escape(
        clean_text(" ".join([title, description, *tags])).lower(), quote=True
    )
    return (
        f'<a class="sim-card" href="{escape(relative_url, quote=True)}"'
        f' data-tags="{tag_data}" data-search="{search_data}">\n'
        f'  <span class="sim-num">{number:02d}</span>\n'
        '  <div class="sim-body">\n'
        f'    <h4 class="sim-name">{escape(title)}</h4>\n'
        f'    <p class="sim-desc">{escape(description)}</p>{tag_row}\n'
        '  </div>\n'
        '  <span class="sim-open" aria-hidden="true">Open</span>\n'
        '</a>'
    )


def build_catalog(pages: list[Path]) -> tuple[str, int, int]:
    page_info = {page: read_page(page) for page in pages}
    folders = collection_directories(pages)
    groups: dict[Path, list[Path]] = {folder: [] for folder in folders}
    for page in pages:
        groups.setdefault(collection_key(page), []).append(page)
    meta_by_folder = {folder: folder_metadata(folder) for folder in folders}

    def sort_key(folder: Path) -> tuple[int, int, str, str]:
        meta = meta_by_folder[folder]
        # The root collection always comes first; then _collection.json order.
        return (
            0 if folder == Path(".") else 1,
            meta["order"],
            meta["title"].lower(),
            folder.as_posix().lower(),
        )

    blocks = []
    number = 0
    for folder in sorted(groups, key=sort_key):
        meta = meta_by_folder[folder]
        members = sorted(
            groups[folder],
            key=lambda item: (
                page_info[item][0].lower(),
                item.relative_to(ROOT).as_posix().lower(),
            ),
        )
        cards = []
        for page in members:
            number += 1
            cards.append(card_html(page, number, page_info[page]))
        count = len(members)
        noun = "simulator" if count == 1 else "simulators"
        grid = "\n".join(textwrap.indent(card, "  ") for card in cards)
        block = textwrap.dedent(
            f"""\
            <div class="collection" data-collection="{escape(collection_anchor(folder), quote=True)}">
              <header class="collection-head">
                <div class="collection-meta">
                  <span class="collection-kicker">Collection</span>
                  <h3 class="collection-title">{escape(meta["title"])}</h3>
                  <p class="collection-desc">{escape(meta["description"])}</p>
                </div>
                <span class="collection-count">{count} {noun}</span>
              </header>
              <div class="sim-grid">
            """
        )
        if grid:
            block += grid + "\n"
        blocks.append(block + "  </div>\n</div>\n")

    return "\n".join(block.rstrip() for block in blocks), number, len(groups)


# --------------------------------------------------------------------------
# File rewriting
# --------------------------------------------------------------------------
def replace_block(text: str, start: str, end: str, content: str) -> str:
    """Replace a marker-delimited block, preserving its indentation."""
    pattern = re.compile(
        rf"^(?P<indent>[ \t]*){re.escape(start)}.*?{re.escape(end)}",
        flags=re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    if not match:
        raise SystemExit(
            f"Missing markers in {INDEX_FILE.name}: {start} … {end}"
        )
    indent = match.group("indent")
    indented = "\n".join(indent + line if line else "" for line in content.splitlines())
    replacement = f"{indent}{start}\n{indented}\n{indent}{end}"
    return text[: match.start()] + replacement + text[match.end() :]


def replace_inline(text: str, start: str, end: str, value: str) -> str:
    pattern = re.compile(
        rf"{re.escape(start)}.*?{re.escape(end)}", flags=re.DOTALL
    )
    if not pattern.search(text):
        raise SystemExit(f"Missing markers in {INDEX_FILE.name}: {start} … {end}")
    return pattern.sub(f"{start}{value}{end}", text, count=1)


def marker_value(text: str, start: str, end: str) -> str:
    pattern = re.compile(
        rf"{re.escape(start)}(.*?){re.escape(end)}", flags=re.DOTALL
    )
    match = pattern.search(text)
    if not match:
        raise SystemExit(f"Missing markers in {INDEX_FILE.name}: {start} … {end}")
    return match.group(1).strip()


def render_index() -> tuple[str, int, int]:
    if not INDEX_FILE.is_file():
        raise SystemExit(f"Could not find {INDEX_FILE}")
    index_html = INDEX_FILE.read_text(encoding="utf-8")

    pages = visible_html_files()
    catalog, sim_count, collection_count = build_catalog(pages)

    # Keep the existing stamp: it records the last content change, not the
    # last run, so --check stays meaningful on the day after a build.
    stamp = (
        marker_value(index_html, UPDATED_START, UPDATED_END)
        or date.today().isoformat()
    )
    updated = replace_block(index_html, CATALOG_START, CATALOG_END, catalog)
    updated = replace_inline(updated, SIM_COUNT_START, SIM_COUNT_END, str(sim_count))
    updated = replace_inline(
        updated, COLLECTION_COUNT_START, COLLECTION_COUNT_END, str(collection_count)
    )
    updated = replace_inline(updated, UPDATED_START, UPDATED_END, stamp)
    return updated, sim_count, collection_count


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit with status 1 if index.html is out of date",
    )
    args = parser.parse_args()

    updated, sim_count, collection_count = render_index()
    current = INDEX_FILE.read_text(encoding="utf-8")

    if updated == current:
        if args.check:
            print(
                f"{INDEX_FILE.name} is up to date "
                f"({sim_count} simulations, {collection_count} collections)."
            )
        else:
            print(
                f"{INDEX_FILE.name} is already up to date "
                f"({sim_count} simulations across {collection_count} collections)."
            )
        return 0

    if args.check:
        print(
            f"{INDEX_FILE.name} is out of date — run: python3 {Path(__file__).name}"
        )
        return 1

    # Content changed: stamp today's date so the marker records the build.
    updated = replace_inline(
        updated, UPDATED_START, UPDATED_END, date.today().isoformat()
    )
    INDEX_FILE.write_text(updated, encoding="utf-8")
    print(
        f"Updated {INDEX_FILE.name}: {sim_count} simulation(s) "
        f"across {collection_count} collection(s)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
