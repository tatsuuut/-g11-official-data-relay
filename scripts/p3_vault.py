"""Offline archive for the 21-file P3 V2 layout (Linux).
Checks saved file bindings only. Does not certify a model release or execution.
No model imports, execution, re-serialization of original files, or networking.
"""
import argparse
import contextlib
import ctypes
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

PHASES = ("morning", "pre_race")
ROLES = ("head", "second", "third")
TACTICAL = {f"{p}_true_{r}".upper(): f"{p}_tactical_{r}.py"
            for p in PHASES for r in ROLES}
BINS = {v + ".bin" for v in TACTICAL.values()}
FILES = (BINS | set(TACTICAL.values()) | {k.lower() + ".py" for k in TACTICAL}
         | {"manifest.json", "morning-positions.json", "racer-history.json.gz"})
ROOT = "p3-true-only-v2"
FORMAT = "P3_LOCAL_VAULT_V1"
LIMIT = 96 * 1024 * 1024
META_LIMIT = 1024 * 1024


class Invalid(ValueError):
    pass


def need(condition, message):
    if not condition:
        raise Invalid(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def parse(raw):
    def unique(items):
        obj = dict(items)
        need(len(obj) == len(items), "duplicate JSON key")
        return obj

    def reject(_):
        raise Invalid("non-finite number")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject)


def digest(value):
    need(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "bad sha256")
    return value


def date_key(value):
    need(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)
         and datetime.date.fromisoformat(value).isoformat() == value, "bad date")
    return value


def directory(path):
    path = Path(path)
    need(".." not in path.parts, "parent traversal")
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        need(stat.S_ISDIR(part.lstat().st_mode), "not a plain directory")
    return path


def separate(first, second):
    need(first != second and first not in second.parents and second not in first.parents,
         "overlapping input and output")


def mode_ok(mode, wanted):
    need(type(mode) is int and 0 <= mode <= 0o777 and mode & wanted == wanted,
         "unsupported mode")
    return mode


def read_handle(path):
    # O_NONBLOCK also prevents a replaced FIFO from blocking a read.
    st = path.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "unsafe input file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    f = os.fdopen(fd, "rb")
    try:
        opened = os.fstat(fd)
        need(os.path.samestat(st, opened) and opened.st_nlink == 1, "file changed at open")
        return f
    except BaseException:
        f.close()
        raise


def stamp(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mode, st.st_nlink,
            st.st_mtime_ns, st.st_ctime_ns)


def transfer(path, dest=None, dest_mode=0o600, expected=None, capture=False, limit=LIMIT):
    """One pass. Destination, if present, belongs to an unpublished temporary tree."""
    h = hashlib.sha256()
    size = 0
    data = bytearray()
    with contextlib.ExitStack() as stack:
        inp = stack.enter_context(read_handle(path))
        before = os.fstat(inp.fileno())
        need(0 < before.st_size <= limit, "unsupported file size")
        mode = mode_ok(stat.S_IMODE(before.st_mode), 0o400)
        if dest is not None:
            out = stack.enter_context(os.fdopen(
                os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"))
        while chunk := inp.read(1024 * 1024):
            size += len(chunk)
            need(size <= limit, "file grew while reading")
            h.update(chunk)
            if dest is not None:
                out.write(chunk)
            if capture:
                data.extend(chunk)
        need(stamp(before) == stamp(os.fstat(inp.fileno())) == stamp(path.lstat())
             and size == before.st_size, "input changed")
        info = {"size": size, "sha256": h.hexdigest(), "mode": mode}
        if expected is not None:
            need(info == expected, "size, hash or mode changed")
        if dest is not None:
            out.flush()
            os.fchmod(out.fileno(), dest_mode)
            os.fsync(out.fileno())
    return info, bytes(data)


def metadata(path, limit=META_LIMIT):
    return transfer(path, capture=True, limit=limit)[1]


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(source, dest):
    """Linux RENAME_NOREPLACE. Never substitute an overwriting rename."""
    libc = ctypes.CDLL(None, use_errno=True)
    need(hasattr(libc, "renameat2"), "atomic no-replace support required")
    result = libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(dest), 1)
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    sync_dir(dest.parent)


def save(path, raw):
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def unseal(document, name):
    need(type(document) is dict and name in document, "missing content seal")
    body = dict(document)
    expected = body.pop(name)
    need(expected == sha(canonical(body)), "invalid content seal")


def validate_manifest(raw, day, entries):
    m = parse(raw)
    unseal(m, "CONTENT_SHA256")
    # VERSION belongs to the saved V2 manifest, not the tactical runtime version.
    # These checks establish field shape, not approval of a specific release.
    need(isinstance(m.get("VERSION"), str)
         and re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", m["VERSION"]), "manifest version")
    digest(m.get("RELEASE_SHA256"))
    need(m["SCHEMA"] == "G11_P3_TRUE_ONLY_MODELS_V2" and m["OPERATIONAL_DATE_JST"] == day
         and m["MORNING_POSITIONS_SHA256"] == entries["morning-positions.json"]["sha256"]
         and m["RACER_HISTORY_SHA256"] == entries["racer-history.json.gz"]["sha256"]
         and type(m["MODELS"]) is dict and set(m["MODELS"]) == set(TACTICAL), "P3 layout mismatch")
    for role, name in TACTICAL.items():
        model = m["MODELS"][role]
        binary = model["NUMERIC_DATA"]
        target = entries[name + ".bin"]
        need(model["FILE"] == name and model["PORTABLE_SHA256"] == entries[name]["sha256"]
             and binary["FILE"] == name + ".bin" and type(binary["BYTES"]) is int
             and binary["BYTES"] == target["size"] and binary["SHA256"] == target["sha256"],
             "P3 numeric binding mismatch")


def validate_binding(authorities, day, entries):
    authority_path = directory(authorities / day)
    authority = parse(metadata(authority_path / "authority.json", 16 * META_LIMIT))
    unseal(authority, "authority_sha256")
    runtime_sha = authority.get("runtime_source_sha")
    need(authority.get("schema") == "G11_DAILY_RUNTIME_AUTHORITY_V1"
         and authority.get("immutable") is True
         and authority.get("operational_date_jst") == day
         and isinstance(runtime_sha, str) and re.fullmatch("[0-9a-f]{40}", runtime_sha),
         "daily authority metadata")
    bindings = directory(authority_path / "bindings" / "MORNING")
    names = list(bindings.iterdir())
    need(len(names) == 1, "missing or ambiguous MORNING binding")
    binding = parse(metadata(names[0], 16 * META_LIMIT))
    unseal(binding, "binding_sha256")
    need(binding.get("schema") == "G11_DAILY_PHASE_AUTHORITY_BINDING_V1"
         and binding.get("executed") is True
         and binding.get("runtime_source_sha") == runtime_sha
         and binding["phase"] == "MORNING" and binding["operational_date_jst"] == day
         and binding["authority_sha256"] == authority["authority_sha256"]
         and names[0].name == binding["binding_sha256"] + ".json"
         and type(binding.get("lock_files")) is dict, "authority mismatch")
    prefix = "g11/" + ROOT + "/" + day + "/"
    expected = {prefix + k: v["sha256"] for k, v in entries.items()}
    need({k: v for k, v in binding["lock_files"].items() if k.startswith(prefix)} == expected,
         "MORNING binding mismatch")
    return {"day": day, "authority_sha256": authority["authority_sha256"],
            "binding_sha256": binding["binding_sha256"], "runtime_source_sha": runtime_sha}


def scan(folder, authorities=None, evidence=None):
    folder = directory(folder)
    day = date_key(folder.name)
    before = stamp(folder.stat())
    need({x.name for x in folder.iterdir()} == FILES, "P3 file set mismatch")
    entries = {}
    for name in sorted(FILES):
        info, data = transfer(folder / name, capture=name == "manifest.json",
                              limit=META_LIMIT if name == "manifest.json" else LIMIT)
        if name == "manifest.json":
            raw = data
        entries[name] = info
    need(before == stamp(folder.stat()), "day changed during scan")
    validate_manifest(raw, day, entries)
    if authorities is not None:
        checked = validate_binding(authorities, day, entries)
        if evidence is not None:
            evidence.update(checked)
    return {"format": FORMAT, "date": day, "files": entries,
            "mode": mode_ok(stat.S_IMODE(folder.stat().st_mode), 0o500)}


def private_folder(path):
    path = directory(path)
    st = path.stat()
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o700, "vault must be private")
    return path


@contextlib.contextmanager
def vault(path, writer=False):
    path = Path(path)
    need(path.name not in ("", ".", ".."), "invalid vault name")
    path = directory(path.parent) / path.name
    if writer and not os.path.lexists(path):
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".p3-init-") as tmp:
            root = Path(tmp) / "vault"
            root.mkdir(mode=0o700)
            for item in ("objects", "days", "pending"):
                (root / item).mkdir(mode=0o700)
            save(root / "FORMAT", FORMAT.encode())
            sync_dir(root)
            publish(root, path)
    fd = os.open(private_folder(path), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if writer else fcntl.LOCK_SH)
        need({p.name for p in path.iterdir()} == {"objects", "days", "pending", "FORMAT"}
             and metadata(path / "FORMAT") == FORMAT.encode(), "vault format")
        for part in ("objects", "days", "pending"):
            private_folder(path / part)
        yield path
    finally:
        os.close(fd)


def record(v, day, pin):
    parent = private_folder(v / "days" / date_key(day))
    need({x.name for x in parent.iterdir()} == {"index.json", "files"}, "unknown day entry")
    plain = private_folder(parent / "files")
    need({x.name for x in plain.iterdir()} == FILES - BINS, "daily file set")
    raw = metadata(parent / "index.json")
    need(sha(raw) == digest(pin), "archive pin mismatch")
    obj = parse(raw)
    need(type(obj) is dict and set(obj) == {"format", "date", "mode", "files", "origin"}
         and obj["format"] == FORMAT and obj["date"] == day and canonical(obj) == raw, "bad index")
    digest(obj["origin"])
    mode_ok(obj["mode"], 0o500)
    need(type(obj["files"]) is dict and set(obj["files"]) == FILES, "invalid archive paths")
    for name, info in obj["files"].items():
        need(type(info) is dict and set(info) == {"sha256", "size", "mode"}
             and type(info["size"]) is int and 0 < info["size"] <= LIMIT, "bad file record")
        digest(info["sha256"])
        mode_ok(info["mode"], 0o400)
    return obj


def stored(info):
    return dict(info, mode=0o600)


def read_day(v, item, target=None):
    day = item["date"]
    if target is not None:
        target.mkdir(mode=0o700)
    for name, info in item["files"].items():
        source = (v / "objects" / info["sha256"] if name in BINS
                  else v / "days" / day / "files" / name)
        _, raw = transfer(source, None if target is None else target / name,
                          info["mode"], stored(info), capture=name == "manifest.json",
                          limit=META_LIMIT if name == "manifest.json" else LIMIT)
        if name == "manifest.json":
            validate_manifest(raw, day, item["files"])
    if target is not None:
        target.chmod(item["mode"])
        sync_dir(target)
        restored = scan(target)
        need(restored == {k: v for k, v in item.items() if k != "origin"}, "restored bytes differ")


def store_day(v, folder, item, authorities, evidence):
    day = item["date"]
    root = v / "days" / day
    raw = canonical(item)
    pin = sha(raw)
    if os.path.lexists(root):
        read_day(v, record(v, day, pin))
        return pin, 0, False
    added = 0
    with tempfile.TemporaryDirectory(dir=v / "pending") as tmp:
        stage = Path(tmp) / "day"
        stage.mkdir(mode=0o700)
        plain = stage / "files"
        plain.mkdir(mode=0o700)
        for name, info in item["files"].items():
            if name in BINS:
                obj = v / "objects" / info["sha256"]
                if os.path.lexists(obj):
                    transfer(obj, expected=stored(info))
                else:
                    scratch = Path(tmp) / "new-object"
                    transfer(folder / name, scratch, expected=info)
                    transfer(scratch, expected=stored(info))
                    publish(scratch, obj)
                    added += info["size"]
            else:
                transfer(folder / name, plain / name, expected=info)
                transfer(plain / name, expected=stored(info))
        save(stage / "index.json", raw)
        need(metadata(stage / "index.json") == raw, "index readback failed")
        sync_dir(plain)
        sync_dir(stage)
        confirmed = {}
        need(scan(folder, authorities, confirmed) == {k: v for k, v in item.items() if k != "origin"}
             and confirmed == evidence,
             "input changed before commit")
        publish(stage, root)
    return pin, added, True


def pack(source, archive, authorities=None):
    source = directory(source)
    archive = Path(archive)
    archive = directory(archive.parent) / archive.name
    direct = re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", source.name)
    base = source.parent if direct else source
    separate(base, archive)
    if authorities is not None:
        authorities = directory(authorities)
        separate(authorities, archive)
    days = [source] if direct else sorted(source.iterdir())
    need(days, "no days")
    for folder in days:
        date_key(folder.name)
        directory(folder)
    pins = {}
    bindings = []
    new_days = new_bytes = all_bytes = 0
    with vault(archive, writer=True) as v:
        for folder in days:
            evidence = {}
            item = scan(folder, authorities, evidence)
            item["origin"] = sha(os.fsencode(base))
            pin, added, created = store_day(v, folder, item, authorities, evidence)
            if authorities is not None:
                bindings.append(dict(evidence, pin=pin))
            new_days += created
            new_bytes += added
            all_bytes += sum(item["files"][k]["size"] for k in BINS)
            pins[item["date"]] = pin
    # Keep external authority receipts separate from content and restore pins.
    return {"pins": pins, "morning_evidence": bindings, "new_days": new_days, "input_bin_bytes": all_bytes,
            "added_bin_bytes": new_bytes, "morning_binding_checked": authorities is not None}


def check(archive, pins, into=None):
    """Verify selected days, or restore all selected days as a single atomic tree."""
    pins = list(pins)
    need(pins, "day pin required")
    with vault(archive) as v:
        if into is not None:
            into = directory(into)
            separate(v, into)
            need(not any(into.iterdir()), "restore destination must be empty")
        entries = []
        for day, pin in pins:
            item = record(v, day, pin)
            if into is not None:
                need(item["origin"] not in {sha(os.fsencode(p)) for p in (into, *into.parents)},
                     "restore inside original not allowed")
            entries.append(item)
        need(len({x["date"] for x in entries}) == len(entries), "duplicate day")
        if into is None:
            for item in entries:
                read_day(v, item)
        else:
            with tempfile.TemporaryDirectory(dir=into, prefix=".p3-restore-") as tmp:
                stage = Path(tmp) / ROOT
                stage.mkdir(mode=0o700)
                for item in entries:
                    read_day(v, item, stage / item["date"])
                sync_dir(stage)
                need({x.name for x in into.iterdir()} == {Path(tmp).name}, "destination changed")
                publish(stage, into / ROOT)
    return {"days": len(entries), "files": len(entries) * len(FILES),
            "action": "restored" if into is not None else "verified"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    put = sub.add_parser("pack")
    put.add_argument("source")
    put.add_argument("archive")
    put.add_argument("--authorities")
    for op in ("verify", "restore"):
        q = sub.add_parser(op)
        q.add_argument("archive")
        q.add_argument("--pin", action="append", required=True, metavar="YYYY-MM-DD=SHA256")
        if op == "restore":
            q.add_argument("--into", required=True)
    args = ap.parse_args()
    try:
        if args.command == "pack":
            result = pack(args.source, args.archive, args.authorities)
        else:
            need(all(x.count("=") == 1 for x in args.pin), "bad pin")
            result = check(args.archive, [x.split("=") for x in args.pin], getattr(args, "into", None))
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        ap.exit(2, "P3 vault validation or I/O failed. No overwrite attempted. Check each date.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
