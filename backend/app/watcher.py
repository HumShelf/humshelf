import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.config import settings
from app.db import engine
from app.indexer import forget_missing_files, is_audio_file, move_file, run_indexer, scan_file
from app.utils.logger import setup_logger

_logger = setup_logger(__name__)

# Upper bound for the growing delay between attempts to index a file that cannot be read yet.
_MAX_RETRY_DELAY_SEC = 60.0
# How often to look for a music folder that is missing, for example on a drive that is not connected.
_FOLDER_CHECK_SEC = 5.0


@dataclass
class _PendingFile:
    """A file waiting to be indexed once it stops changing."""

    signature: Optional[tuple[int, int]]
    due: float
    attempts: int = 0


class PendingFiles:
    """
    Holds new files back until they are completely written, then indexes them.

    A filesystem event arrives as soon as a copy starts, when the file cannot be read yet.
    Files are indexed once their size and modification time stay the same for
    ``WATCHER_SETTLE_SECONDS``, and retried with a growing delay if reading still fails.
    """

    def __init__(self) -> None:
        self._files: dict[Path, _PendingFile] = {}
        self._removed: dict[Path, float] = {}
        self._lock = threading.Lock()

    def add(self, path: Path) -> None:
        """Queue an audio file for indexing; other files and already queued ones are ignored."""
        if not is_audio_file(path):
            return
        with self._lock:
            if path not in self._files:
                _logger.info("New file detected: %s", path)
                due = time.monotonic() + settings.WATCHER_SETTLE_SECONDS
                self._files[path] = _PendingFile(_file_signature(path), due)

    def remove(self, path: Path) -> None:
        """Queue a deleted file or folder. Many programs replace a file by deleting it first."""
        with self._lock:
            self._removed[path] = time.monotonic() + settings.WATCHER_SETTLE_SECONDS

    def process_due(self) -> None:
        """Handle every deleted path and index every queued file that has settled."""
        self._process_removed()
        with self._lock:
            now = time.monotonic()
            due = [(path, pending) for path, pending in self._files.items() if pending.due <= now]
        for path, pending in due:
            if self._process(path, pending):
                with self._lock:
                    self._files.pop(path, None)

    def _process_removed(self) -> None:
        """Mark the tracks of deleted files as unavailable."""
        with self._lock:
            now = time.monotonic()
            due = [path for path, when in self._removed.items() if when <= now]
            for path in due:
                del self._removed[path]
        if not due:
            return
        with Session(engine) as session:
            count = sum(forget_missing_files(path, session) for path in due)
        if count:
            _logger.info("Files deleted from the library: %d", count)

    @staticmethod
    def _process(path: Path, pending: _PendingFile) -> bool:
        """Handle one due file; return True when it can leave the queue."""
        signature = _file_signature(path)
        if signature is None:
            _logger.info("File disappeared before indexing: %s", path)
            return True
        if signature != pending.signature:
            pending.signature = signature
            pending.attempts = 0
            pending.due = time.monotonic() + settings.WATCHER_SETTLE_SECONDS
            return False

        with Session(engine) as session:
            if scan_file(path, session):
                return True
        pending.attempts += 1
        if pending.attempts >= settings.WATCHER_MAX_ATTEMPTS:
            _logger.error("Giving up on %s after %s attempts", path, pending.attempts)
            return True
        delay = min(settings.WATCHER_SETTLE_SECONDS * 2**pending.attempts, _MAX_RETRY_DELAY_SEC)
        pending.due = time.monotonic() + delay
        return False


def _file_signature(path: Path) -> Optional[tuple[int, int]]:
    """Return the size and modification time of a file, or None if it does not exist."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns


class LibraryHandler(FileSystemEventHandler):
    """
    Event handler for monitoring music library filesystem changes.
    """

    def __init__(self, pending: PendingFiles) -> None:
        super().__init__()
        self._pending = pending

    def on_created(self, event: FileSystemEvent) -> None:
        """
        Handle new file creation.
        """
        if not event.is_directory:
            self._pending.add(Path(os.fsdecode(event.src_path)))

    def on_moved(self, event: FileSystemEvent) -> None:
        """
        Handle file relocation.
        """
        if not event.is_directory:
            target = Path(os.fsdecode(event.dest_path))
            if is_audio_file(target) and self._follow(Path(os.fsdecode(event.src_path)), target):
                return
            self._pending.add(target)

    @staticmethod
    def _follow(source: Path, target: Path) -> bool:
        """Update the track of a moved file; False if there is none or the database is busy."""
        try:
            with Session(engine) as session:
                return move_file(source, target, session)
        except SQLAlchemyError:
            # An error here would end the observer thread. The file is indexed as a new one instead.
            _logger.exception("Could not follow the moved file %s", target)
            return False

    def on_deleted(self, event: FileSystemEvent) -> None:
        """
        Handle a deleted file or folder.
        """
        self._pending.remove(Path(os.fsdecode(event.src_path)))


def follow_library() -> None:
    """Watch the current music folder forever, also after the user chooses another one."""
    while True:
        folder = settings.MUSIC_PATH
        if settings.is_standalone() and not os.path.isdir(folder):
            _logger.warning("Music folder not found, waiting for it: %s", folder)
            while settings.MUSIC_PATH == folder and not os.path.isdir(folder):
                time.sleep(_FOLDER_CHECK_SEC)
            if settings.MUSIC_PATH == folder:
                run_indexer()
            continue
        start_watcher(folder)
        # Reached at once if the folder cannot be watched, which has been logged.
        while settings.MUSIC_PATH == folder:
            time.sleep(_FOLDER_CHECK_SEC)


def start_watcher(library_path: str) -> None:
    """
    Watch a music folder until another one is chosen.

    Args:
        library_path: Absolute path to the library directory to monitor.
    """
    lib = Path(library_path)
    if not lib.exists():
        try:
            lib.mkdir(parents=True, exist_ok=True)
            _logger.info("Created library directory for watcher: %s", lib)
        except OSError as exc:
            _logger.error(
                "Cannot start library watcher — %s does not exist and could not be "
                "created (%s). In Docker, set MUSIC_PATH to the path inside the "
                "container (e.g. /app/library), matching your volume mount.",
                library_path,
                exc,
            )
            return
    if not lib.is_dir():
        _logger.error(
            "Library path is not a directory; skipping watcher: %s", library_path
        )
        return

    pending = PendingFiles()
    event_handler = LibraryHandler(pending)
    observer = Observer()
    # Same spelling of the path as in the full scan, so both find the same database rows.
    observer.schedule(event_handler, str(lib), recursive=True)
    observer.start()
    _logger.info("Library watcher started on %s", lib)
    try:
        while settings.MUSIC_PATH == library_path:
            time.sleep(1)
            try:
                pending.process_due()
            except Exception:  # pylint: disable=broad-exception-caught
                # Keep watching: one bad round must not end the background thread.
                _logger.exception("Library watcher could not process new files")
    except KeyboardInterrupt:
        pass
    _logger.info("Library watcher stopping...")
    observer.stop()
    observer.join()
