"""Check tracked Markdown links, heading anchors and explicit source-file references.

Run from any directory. Does not load bot configuration or runtime databases.
External URLs and ignored runtime data paths are outside this offline check.
"""
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]


def anchors(text):
    counts = {}
    result = set()
    # Code samples do not contribute document heading anchors.
    text = re.sub(r"^```.*?^```[^\n]*", "", text, flags=re.M | re.S)
    for heading in re.findall(r"^#{1,6} (.+)$", text, re.M):
        heading = re.sub(r"[*`]", "", heading).lower()
        slug = "".join(c for c in heading if unicodedata.category(c)[0] in "LNM"
                       or c in " -_").replace(" ", "-")
        number = counts.get(slug, 0)
        counts[slug] = number + 1
        result.add(slug + (f"-{number}" if number else ""))
    return result


def main():
    paths = subprocess.check_output(
        ["git", "ls-files", "*.md"], cwd=ROOT, text=True).splitlines()
    errors = []
    links = 0
    references = set()
    for name in paths:
        path = ROOT / name
        text = path.read_text(encoding="utf-8")
        for target in re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", text):
            if re.match(r"[a-z]+:", target):
                continue
            target = unquote(target.strip("<>"))
            file, _, fragment = target.partition("#")
            destination = path.parent / file if file else path
            links += 1
            if not destination.exists():
                errors.append(f"{name}: missing link {target}")
            elif fragment and (not destination.is_file() or
                               fragment not in anchors(destination.read_text(encoding="utf-8"))):
                errors.append(f"{name}: missing anchor {target}")
        for ref in re.findall(r"`([^`\n]+)`", text):
            if re.fullmatch(r"(?:bot|tests|scripts|docs)/[\w./-]+\.(?:py|json|md|csv)", ref):
                references.add(ref)
                if not (ROOT / ref).is_file():
                    errors.append(f"{name}: missing source reference {ref}")
            elif re.fullmatch(r"(?:test_[\w]+|[\w]+_fidelity)\.(?:py|csv)", ref):
                references.add(ref)
                if not any((ROOT / folder / ref).is_file() for folder in ("tests", "tests/fixtures")):
                    errors.append(f"{name}: missing test reference {ref}")
    print(f"{len(paths)} Markdown files; {links} internal links/anchors; "
          f"{len(references)} source references")
    print("\n".join(errors) if errors else "PASS")
    raise SystemExit(bool(errors))


if __name__ == "__main__":
    main()
