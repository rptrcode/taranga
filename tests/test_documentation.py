"""Check local links and feature references in the maintained project docs."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
MAINTAINED_DOCS = (
    ROOT / "AGENTS.md",
    ROOT / "README.md",
    ROOT / "TROUBLESHOOTING.md",
    DOCS / "architecture.md",
    DOCS / "features.md",
    DOCS / "ideas.md",
    DOCS / "roadmap.md",
    *sorted((DOCS / "adr").glob("*.md")),
)
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^\s)]+)\)")
FEATURE_ID = re.compile(r"#(\d+[a-z]?)\b")


def test_maintained_docs_local_link_targets_exist() -> None:
    """Check relative file and directory targets without network access."""
    missing = []
    for document in MAINTAINED_DOCS:
        for line_number, line in enumerate(document.read_text().splitlines(), start=1):
            for link in MARKDOWN_LINK.findall(line):
                target = urlsplit(link)
                if target.scheme or target.netloc or not target.path or target.path.startswith("/"):
                    continue
                if not (document.parent / unquote(target.path)).exists():
                    missing.append(f"{document.relative_to(ROOT)}:{line_number}: {link}")
    assert not missing, "Missing local link targets:\n" + "\n".join(missing)


def test_roadmap_and_ideas_reference_catalog_features() -> None:
    """Keep feature IDs unique and committed features assigned to the roadmap."""
    catalog = (DOCS / "features.md").read_text()
    catalog_ids = re.findall(r"\| #(\d+[a-z]?)\b", catalog)
    assert catalog_ids, "No feature rows found"
    assert len(catalog_ids) == len(set(catalog_ids)), "Duplicate feature IDs"
    known_ids = set(catalog_ids)

    roadmap = (DOCS / "roadmap.md").read_text()
    roadmap_ids = set(FEATURE_ID.findall(roadmap))
    # The roadmap abbreviates consecutive IDs as ranges, such as #1–#19.
    for first, last in re.findall(r"#(\d+)`–`#(\d+)", roadmap):
        roadmap_ids.update(str(number) for number in range(int(first), int(last) + 1))

    idea_ids = set(FEATURE_ID.findall((DOCS / "ideas.md").read_text()))
    unknown_ids = (roadmap_ids | idea_ids) - known_ids
    unassigned_ids = known_ids - roadmap_ids
    assert not unknown_ids, "Unknown feature IDs: " + ", ".join(sorted(unknown_ids))
    assert not unassigned_ids, "Features missing a phase: " + ", ".join(sorted(unassigned_ids))
