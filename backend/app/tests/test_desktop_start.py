"""Start of the desktop app: output without a console, bundled programs, and a second start."""

import json
import os
import sys
from pathlib import Path

import pytest

from app import desktop
from app.standalone import single_instance


def test_output_goes_to_a_file_without_a_console(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert desktop._collect_output() is None
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    collected = desktop._collect_output()
    assert collected is not None
    print("early")
    (tmp_path / "logs").mkdir()
    desktop._write_output_to_file(collected, str(tmp_path))
    print("Čeština")
    sys.stdout.close()
    assert (tmp_path / "logs" / "start.log").read_text(encoding="utf-8") == "early\nČeština\n"


def test_bundled_programs_are_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ending = ".exe" if os.name == "nt" else ""
    for name in ("ffmpeg", "deno"):
        (tmp_path / name).mkdir()
        (tmp_path / name / f"{name}{ending}").touch()
    assert desktop._bundled_program("deno") is None
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert desktop._bundled_program("deno") == str(tmp_path / "deno" / f"deno{ending}")
    assert desktop._bundled_program("other") is None


@pytest.mark.skipif(sys.platform != "win32", reason="uses a Windows mutex")
def test_second_start_is_noticed_per_data_folder(tmp_path: Path) -> None:
    assert single_instance.acquire(tmp_path / "a")
    assert not single_instance.acquire(tmp_path / "A")
    assert single_instance.acquire(tmp_path / "b")


def test_running_app_in_the_browser_is_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(single_instance.sys, "platform", "linux")
    monkeypatch.setattr(single_instance.webbrowser, "open", opened.append)
    single_instance.show_running(tmp_path)
    (tmp_path / "runtime.json").write_text(json.dumps({"url": "http://127.0.0.1:1/"}), encoding="utf-8")
    single_instance.show_running(tmp_path)
    assert opened == ["http://127.0.0.1:1/"]
