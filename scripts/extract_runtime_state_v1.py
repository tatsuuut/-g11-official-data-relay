"""Restore the complete authenticated state in one gzip pass, then expose it.

The caller must finish GPG authentication first. No state is selected or omitted;
the existing authority, source and LOCK hash checks still run after restoration.
"""
from __future__ import annotations

import gzip
from contextlib import contextmanager
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile
import time


@contextmanager
def gzip_stream(archive, decompressor):
    if decompressor not in ('auto', 'python', 'igzip'):
        raise ValueError('G11_STATE_DECOMPRESSOR')
    native = shutil.which('igzip') if decompressor != 'python' else None
    if decompressor == 'igzip' and not native:
        raise ValueError('G11_STATE_NATIVE_GZIP_UNAVAILABLE')
    if not native:
        with gzip.open(archive, 'rb') as stream:
            yield stream
        return
    child = subprocess.Popen([native, '-d', '-c', '--', str(archive.absolute())],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        yield child.stdout
        # The caller has drained past the tar end. CRC/truncation failure must
        # still prevent exposure even when every tar member looked valid.
        if child.wait() != 0:
            raise gzip.BadGzipFile('G11_STATE_GZIP_STREAM_INVALID')
    finally:
        child.stdout.close()
        if child.poll() is None:
            child.terminate()
            child.wait()


def extract_complete_state(archive: Path, destination: Path, *, decompressor='auto', inventory_path=None) -> None:
    archive, destination = Path(archive), Path(destination).absolute()
    if destination.is_symlink() or (destination.exists() and
            (not destination.is_dir() or any(destination.iterdir()))):
        raise ValueError('G11_STATE_DESTINATION_NOT_EMPTY')
    if any(p.is_symlink() for p in destination.parents):
        raise ValueError('G11_STATE_DESTINATION_SYMLINK')
    started = time.monotonic()
    staging = Path(tempfile.mkdtemp(prefix='.g11-state-extract-', dir=destination.parent))
    seen: set[str] = set()
    count = 0

    def checked_members(handle):
        nonlocal count
        for member in handle:
            path = PurePosixPath(member.name)
            if (path.is_absolute() or '..' in path.parts or member.issym() or member.islnk()
                    or not (member.isfile() or member.isdir())
                    or (str(path) == '.' and not member.isdir())):
                raise ValueError('G11_RELAY_UNSAFE_STATE_ARCHIVE')
            name = str(path)
            if name in seen:
                raise ValueError('G11_STATE_DUPLICATE_ARCHIVE_PATH')
            seen.add(name)
            count += 1
            yield member

    try:
        with gzip_stream(archive, decompressor) as compressed:
            # Bound the stream buffers while reducing small reads and writes.
            with tarfile.open(fileobj=compressed, mode='r|', bufsize=64 * 1024,
                              copybufsize=256 * 1024) as handle:
                handle.extractall(staging, members=checked_members(handle), filter='data')
            # tar stops at its end marker; also consume the gzip footer/CRC.
            while compressed.read(1024 * 1024):
                pass
        if not count:
            raise ValueError('G11_RELAY_EMPTY_STATE_ARCHIVE')
        # A failed validation never exposes a partial state. rmdir also rejects
        # a destination that became nonempty while extraction was in progress.
        if os.path.lexists(staging/'.g11-p3-shared-v1.json'):
            from p3_shared_state_v1 import rehydrate
            rehydrate(staging)
        if destination.exists():
            destination.rmdir()
        os.replace(staging, destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print(f'G11_COMPLETE_STATE_EXTRACT=PASS MEMBERS={count} '
          f'SECONDS={time.monotonic() - started:.3f} PASSES=1 '
          f'DECOMPRESSOR={"IGZIP" if decompressor != "python" and shutil.which("igzip") else "PYTHON"}')
    if inventory_path is not None:
        try:
            from encrypt_runtime_state_v1 import save_base_inventory
            save_base_inventory(destination, inventory_path)
        except (OSError, ValueError):
            Path(inventory_path).unlink(missing_ok=True)
            print('G11_DELTA_BASE_INDEX=UNAVAILABLE_FULL_CHECKPOINT_RETAINED')
