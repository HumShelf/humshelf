"""Write the licenses of everything that the Windows build contains into one text file.

Usage: python third_party.py <output file> <ffmpeg license file>
"""

import sys
from importlib.metadata import Distribution, distributions
from pathlib import Path

_LINE = "=" * 78
_INTRO = """HumShelf is free software under the GNU General Public License, version 3 (see LICENSE.txt).
Source code: https://github.com/HumShelf/humshelf

The Windows version contains the programs and libraries below, each under its own license.
"""
_FFMPEG = """FFmpeg (separate program, GPL version 3)
Build: https://github.com/GyanD/codexffmpeg/releases
Source code of FFmpeg and of the libraries in it: https://www.gyan.dev/ffmpeg/builds/ and https://ffmpeg.org/download.html
"""
_OTHERS = """Deno (separate program, MIT License, Copyright 2018-2026 the Deno authors)
Source code: https://github.com/denoland/deno

Python (Python Software Foundation License)
https://docs.python.org/3/license.html

Lucide icons and the Inter font: see the files in _internal/app/static/vendor.
"""


def _describe(package: Distribution) -> str:
    """Return name, version, license and license texts of a Python package."""
    data = package.metadata
    kind = data.get("License-Expression") or (data.get("License") or "see below").strip().splitlines()[0]
    links = [link.split(",", 1)[-1].strip() for link in data.get_all("Project-URL") or []]
    texts = [
        file.read_text(encoding="utf-8", errors="replace").strip()
        for file in (package.locate_file(path) for path in package.files or [])
        if isinstance(file, Path) and ".dist-info" in str(file) and file.is_file()
        and file.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE"))
    ]
    header = f"{data['Name']} {package.version}\nLicense: {kind}\n{data.get('Home-page') or (links or [''])[0]}"
    return "\n\n".join([header, *texts])


def main() -> None:
    """Write the file."""
    output, ffmpeg_license = Path(sys.argv[1]), Path(sys.argv[2])
    packages = sorted(distributions(), key=lambda package: package.metadata["Name"].lower())
    parts = [_INTRO, _FFMPEG + "\n" + ffmpeg_license.read_text(encoding="utf-8", errors="replace"), _OTHERS]
    parts += [_describe(package) for package in packages]
    output.write_text(f"\n\n{_LINE}\n\n".join(parts), encoding="utf-8")


if __name__ == "__main__":
    main()
