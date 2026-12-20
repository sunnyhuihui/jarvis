"""Compare one release wheel with the freshly built client and Python sources."""

import sys
import tomllib
from pathlib import Path
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
package = root / "jarvis"
static = package / "static"
sources = [
    *package.glob("*.py"),
    *package.glob("*.swift"),
    *(p for p in static.rglob("*") if p.is_file()),
]
expected = {p.relative_to(root).as_posix(): p for p in sources}
for name in ("index.html", "jarvis.png", "jarvis.svg", "THIRD_PARTY.md", "LOBE_ICONS_LICENSE.txt"):
    if not (static / name).is_file():
        sys.exit(f"Missing web build file: {name}")
for ext in ("js", "css"):
    if not any((static / "assets").glob(f"*.{ext}")):
        sys.exit(f"Missing web assets: {ext}")

if len(sys.argv) != 2:
    sys.exit("Usage: python scripts/verify_wheel.py dist/<one wheel>.whl")
info = f"jarvis_local_kb-{version}.dist-info/"
with ZipFile(sys.argv[1]) as wheel:
    names = wheel.namelist()
    files = {name for name in names if not name.startswith(info)}
    if len(names) != len(set(names)) or files != expected.keys():
        sys.exit(f"Duplicate, missing or extra files: {sorted(files ^ expected.keys())}")
    expected[info + "licenses/LICENSE"] = root / "LICENSE"
    for name, path in expected.items():
        if wheel.read(name) != path.read_bytes():
            sys.exit(f"Unexpected content: {name}")
print(f"Jarvis {version}: verified {len(files)} application files and MIT license")
