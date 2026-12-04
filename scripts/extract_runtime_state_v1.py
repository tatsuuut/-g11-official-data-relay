"""Restore the complete authenticated state in one gzip pass, then expose it.

The caller must finish GPG authentication first. No state is selected or omitted;
the existing authority, source and LOCK hash checks still run after restoration.
"""
from __future__ import annotations

import gzip
import hashlib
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


class IndexedTar(tarfile.TarFile):
    """Hash regular members as their authenticated bytes are written to staging."""
    def makefile(self, member, targetpath):
        if member.sparse is not None:
            # Keep the standard sparse writer; inventory reads its logical bytes.
            return super().makefile(member, targetpath)
        digest = hashlib.sha256()
        self.fileobj.seek(member.offset_data)
        remaining = member.size
        with open(targetpath, 'xb') as output:
            while remaining:
                size = min(remaining, 256 * 1024)
                data = self.fileobj.read(size)
                if len(data) != size:
                    raise tarfile.ReadError('unexpected end of data')
                output.write(data)
                digest.update(data)
                remaining -= size
        self.member_digest = digest.hexdigest()


def file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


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
    extracted = {}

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
            # extractall resumes this generator after applying the file mode
            # and mtime. The private staging tree is still unpublished.
            if inventory_path is not None and member.isfile() and member.sparse is None:
                extracted[os.path.join(destination, name)] = (
                    file_identity((staging / path).stat()), handle.member_digest)

    try:
        with gzip_stream(archive, decompressor) as compressed:
            reader = IndexedTar if inventory_path is not None else tarfile.TarFile
            with reader.open(fileobj=compressed, mode='r|', bufsize=256 * 1024) as handle:
                handle.extractall(staging, members=checked_members(handle), filter='data')
            # tar stops at its end marker; also consume the gzip footer/CRC.
            while compressed.read(1024 * 1024):
                pass
        if not count:
            raise ValueError('G11_RELAY_EMPTY_STATE_ARCHIVE')
        # A failed validation never exposes a partial state. rmdir also rejects
        # a destination that became nonempty while extraction was in progress.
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
            from encrypt_runtime_state_v1 import file_sha, save_base_inventory

            def extracted_sha(path, info):
                entry = extracted.get(os.fspath(path))
                if entry and entry[0] == file_identity(info):
                    return entry[1]
                return file_sha(path)

            save_base_inventory(destination, inventory_path, digest_file=extracted_sha)
        except (OSError, ValueError):
            Path(inventory_path).unlink(missing_ok=True)
            print('G11_DELTA_BASE_INDEX=UNAVAILABLE_FULL_CHECKPOINT_RETAINED')
