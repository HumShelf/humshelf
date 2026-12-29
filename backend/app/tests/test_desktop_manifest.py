"""The Windows manifest of the desktop app (packaging/HumShelf.manifest)."""

import xml.etree.ElementTree as ElementTree
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]


def _values() -> dict[str, str]:
    """Return the text of all manifest elements by their name without the namespace."""
    root = ElementTree.parse(_BACKEND / "packaging" / "HumShelf.manifest").getroot()
    return {element.tag.rpartition("}")[2]: (element.text or "").strip() for element in root.iter()}


def test_desktop_app_is_sharp_on_every_monitor() -> None:
    values = _values()
    assert values["dpiAwareness"].startswith("PerMonitorV2")
    assert values["longPathAware"] == "true"


def test_desktop_build_uses_the_manifest() -> None:
    assert '"HumShelf.manifest"' in (_BACKEND / "desktop.spec").read_text(encoding="utf-8")
