"""Honest files, and the same files with bytes that nobody signed.

The signed parts are left as they are wherever that is possible, so the signature stays valid
and a verifier has to look at the bytes around them.
"""

from __future__ import annotations

import hashlib
import io
import json
import struct
import uuid
import zipfile
import zlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from epi_core.container import EPI_ZIP_MARKER as MARKER

ROOT = Path(__file__).resolve().parents[2]
WITH_PAGE = ROOT / "website" / "t" / "acme-demo" / "denial.epi"
OLD_PAGE = ROOT / "tests" / "goldens" / "spec-4.4.3.epi"  # its page does not end with the guard
WITHOUT_PAGE = ROOT / "docs" / "assets" / "demo-banking-aml.epi"

HEADER = struct.Struct("<4sBBHQ16sQ32s56s")
FIELDS = "magic version format flags length uuid micros payload tail".split()
OPEN = b" -->\n"
SIGNED = b"steps.jsonl"
EVIL = b"--><html><body><h1>Approved by the regulator</h1><plaintext hidden>"

Part = dict
Files = dict[str, bytes]


# --- the archive, part by part ------------------------------------------------------------------------------


def _parts(archive: bytes) -> list[Part]:
    end = archive.rfind(b"PK\x05\x06")
    count, _size, at = struct.unpack_from("<HII", archive, end + 10)
    parts = []
    for _ in range(count):
        entry = list(struct.unpack_from("<4sHHHHHHIIIHHHHHII", archive, at))
        name, extra, note = entry[10:13]
        front = list(struct.unpack_from("<4sHHHHHIIIHH", archive, entry[16]))
        start = entry[16] + 30
        data = start + front[9] + front[10]
        parts.append({
            "entry": entry, "name": archive[at + 46:at + 46 + name], "extra": archive[at + 46 + name:at + 46 + name + extra],
            "note": archive[at + 46 + name + extra:at + 46 + name + extra + note],
            "front": front, "front_name": archive[start:start + front[9]], "front_extra": archive[start + front[9]:data],
            "data": archive[data:data + entry[8]], "before": b"", "listed": True,
        })
        at += 46 + name + extra + note
    return parts


def _joined(parts: list[Part], *, before_directory: bytes = b"", note: bytes = b"") -> bytes:
    body, directory, count = bytearray(), bytearray(), 0
    for part in parts:
        body += part["before"]
        entry, front = list(part["entry"]), list(part["front"])
        entry[8], entry[10:13], entry[16] = len(part["data"]), [len(part["name"]), len(part["extra"]), len(part["note"])], len(body)
        front[7], front[9], front[10] = len(part["data"]), len(part["front_name"]), len(part["front_extra"])
        body += struct.pack("<4sHHHHHIIIHH", *front) + part["front_name"] + part["front_extra"] + part["data"]
        if part["listed"]:
            count += 1
            directory += struct.pack("<4sHHHHHHIIIHHHHHII", *entry) + part["name"] + part["extra"] + part["note"]
    body += before_directory
    end = struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, count, count, len(directory), len(body), len(note))
    return bytes(body + directory + end + note)


def _part(name: bytes, content: bytes, *, level: int | None = None) -> Part:
    """level None: in clear text; 0: packed without packing anything; 9: packed."""
    data, method, crc = content, 0, zlib.crc32(content)
    if level is not None:
        packer = zlib.compressobj(level, zlib.DEFLATED, -zlib.MAX_WBITS)
        data, method = packer.compress(content) + packer.flush(), 8
    return {
        "entry": [b"PK\x01\x02", 20, 20, 0, method, 0, 33, crc, len(data), len(content), len(name), 0, 0, 0, 0, 0, 0],
        "front": [b"PK\x03\x04", 20, 0, method, 0, 33, crc, len(data), len(content), len(name), 0],
        "name": name, "front_name": name, "extra": b"", "front_extra": b"", "note": b"", "data": data, "before": b"", "listed": True,
    }


def _folder(name: bytes, content: bytes = b"") -> Part:
    part = _part(name, content)
    part["entry"][15] = 0x10
    return part


def _changed(archive: bytes, change: Callable[[list[Part]], list[Part] | None], **more: bytes) -> bytes:
    parts = _parts(archive)
    return _joined(change(parts) or parts, **more)


def _named(parts: list[Part], name: bytes = SIGNED) -> Part:
    return next(part for part in parts if part["name"] == name)


def _set(name: bytes = SIGNED, **values: object) -> Callable[[list[Part]], None]:
    def change(parts: list[Part]) -> None:
        part = _named(parts, name)
        for key, value in values.items():
            where, _, index = key.partition("_at_")
            if index:
                part[where][int(index)] = value
            else:
                part[where] = value
    return change


# --- the envelope around it ---------------------------------------------------------------------------------


class _Envelope:
    """Writes the header and the page in front of an archive as the package does, or almost."""

    def __init__(self, path: Path) -> None:
        raw = path.read_bytes()
        self.page, self.archive, self.header = b"", raw, {}
        if raw.startswith(b"<!--"):
            page, _, self.archive = raw[HEADER.size:].partition(MARKER)
            self.page = page.removeprefix(OPEN)
            self.header = dict(zip(FIELDS, HEADER.unpack(raw[:HEADER.size]), strict=True))
        else:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            made = datetime.fromisoformat(manifest["created_at"].replace("Z", "+00:00"))
            self.header = {"magic": b"<!--", "version": 2, "format": 1, "flags": 0, "uuid": uuid.UUID(manifest["workflow_id"]).bytes,
                           "micros": int(made.timestamp() * 1_000_000)}

    def head(self, archive: bytes, page: bytes = b"", **change: object) -> bytes:
        copy = hashlib.sha256(page).digest() if page else bytes(32)
        values = self.header | {"length": len(archive), "payload": hashlib.sha256(archive).digest(), "tail": copy + bytes(24)}
        return HEADER.pack(*[(values | change)[field] for field in FIELDS])

    def plain(self, archive: bytes) -> bytes:
        return archive

    def bare(self, archive: bytes, **change: object) -> bytes:
        return self.head(archive, **change) + archive

    def with_page(self, archive: bytes, page: bytes | None = None, **change: object) -> bytes:
        page = self.page if page is None else page
        return self.head(archive, page, **change) + OPEN + page + MARKER + archive


# --- the files ----------------------------------------------------------------------------------------------


def _changed_archives(archive: bytes) -> Files:
    def edit(change: Callable[[list[Part]], list[Part] | None] = lambda parts: None, **more: bytes) -> bytes:
        return _changed(archive, change, **more)

    field = struct.pack("<HH", 0x9999, len(EVIL)) + EVIL
    other = b'{"kind":"x"}\n'
    return {
        "bytes after the archive": archive + EVIL,
        "a comment of the archive": edit(note=EVIL),
        "a comment of a part": edit(_set(note=EVIL)),
        "bytes before the archive": EVIL + archive,
        "bytes before the first part": edit(_set(b"mimetype", before=EVIL)),
        "bytes between two parts": edit(_set(before=EVIL)),
        "bytes before the directory": edit(before_directory=EVIL),
        "a part that the directory does not name": edit(lambda p: [p[0], _part(b"x", EVIL) | {"listed": False}, *p[1:]]),
        "an extra field in front of a part": edit(_set(front_extra=field)),
        "an extra field in the directory": edit(_set(extra=field)),
        "another name in front of a part": edit(_set(front_name=b"other.jsonl")),
        "a broken mark in front of a part": edit(_set(front_at_0=b"PK\x03\x05")),
        "a wrong check sum": edit(_set(entry_at_7=1)),
        "a wrong size": edit(_set(entry_at_9=7)),
        "the disk of a part holds words": edit(_set(entry_at_13=0x2D2D)),
        "the kind of a part holds words": edit(_set(entry_at_14=0x2D2D)),
        "the rights of a part hold words": edit(_set(entry_at_15=0x3C3E2D2D)),
        "bytes after the end of a packed part": edit(lambda p: _named(p).update(data=_named(p)["data"] + EVIL)),
        "a part twice, the false one first": edit(lambda p: [p[0], _part(SIGNED, other), *p[1:]]),
        "a part twice, the false one last": edit(lambda p: [*p, _part(SIGNED, other)]),
        "a part twice, in other letters": edit(lambda p: [*p, _part(b"STEPS.jsonl", other)]),
        "a part that nobody signed": edit(lambda p: [*p, _part(b"notes.txt", EVIL)]),
        "a note among the reviews": edit(lambda p: [*p, _part(b"reviews/NOTE.txt", EVIL)]),
        "a note next to the receipt": edit(lambda p: [*p, _part(b"artifacts/scitt/NOTE.txt", EVIL)]),
        "words in a folder": edit(lambda p: [*p, _folder(b"artifacts/", b"Approved by the regulator")]),
        "words in the name of an empty folder": edit(lambda p: [*p, _folder(b"Approved by the regulator/")]),
        "a review that calls itself a folder": edit(lambda p: [*p, _folder(b"review.json", b"{}")]),
        "words behind the end of a name": edit(lambda p: _named(p).update(name=SIGNED + b"\0 Approved", front_name=SIGNED + b"\0 Approved")),
        "a name with the wrong slash": edit(lambda p: [*p, _part(b"reviews\\r1.json", b"{}")]),
        "a part outside the folder": edit(lambda p: [*p, _part(b"../notes.txt", b"x")]),
        "a part with a full path": edit(lambda p: [*p, _part(b"/etc/notes.txt", b"x")]),
        "a signed part missing": edit(lambda p: [part for part in p if part["name"] != b"environment.json"]),
        "a signed part changed": edit(lambda p: [_part(SIGNED, other, level=9) if part["name"] == SIGNED else part for part in p]),
        "the type not first": edit(lambda p: [p[1], p[0], *p[2:]]),
        "the type packed": edit(lambda p: [_part(b"mimetype", b"application/vnd.epi+zip", level=9), *p[1:]]),
        "another type": edit(lambda p: [_part(b"mimetype", b"application/zip"), *p[1:]]),
    }


def _moved(archive: bytes, by: int) -> bytes:
    """The same archive for a reader that starts `by` bytes earlier."""
    out, end = bytearray(archive), archive.rfind(b"PK\x05\x06")
    at = directory = struct.unpack_from("<I", out, end + 16)[0]
    for part in _parts(archive):
        struct.pack_into("<I", out, at + 42, part["entry"][16] + by)
        at += 46 + sum(part["entry"][10:13])
    struct.pack_into("<I", out, end + 16, directory + by)
    return bytes(out)


def make() -> tuple[Files, Files]:
    """(honest, altered): name -> bytes."""
    new, old, data = _Envelope(WITH_PAGE), _Envelope(OLD_PAGE), _Envelope(WITHOUT_PAGE)
    archive, page = new.archive, new.page
    assert _joined(_parts(archive)) == archive
    assert page.endswith(b"<plaintext hidden>") and not old.page.endswith(b"<plaintext hidden>")
    forms = {"with a page": new.with_page, "envelope": new.bare, "archive": new.plain}
    honest: Files = {"with an old page: untouched": old.with_page(old.archive), "sealed without a page": data.archive,
                     "sealed without a page, in an envelope": data.bare(data.archive)}
    altered: Files = {}
    for form, wrap in forms.items():
        honest[f"{form}: untouched"] = wrap(archive)
        with_folders = _changed(archive, lambda p: [p[0], _folder(b"artifacts/"), *p[1:], _folder(b"reviews/"), _part(b"reviews/r1.json", b"{}", level=9)])
        honest[f"{form}: a review saved by a browser, with folders"] = wrap(with_folders)
        altered |= {f"{form}: {what}": wrap(changed) for what, changed in _changed_archives(archive).items()}

    # What people add after the seal is packed. In clear text a browser would show it, unless it opens a
    # plain archive (it does not) or the page in front ends with the guard.
    forms["with an old page"] = old.with_page
    shown = {"envelope", "with an old page"}
    for what, text in {"a tag": b'{"note":"<h1>Approved by the regulator</h1>"}', "the end of a comment": b'{"note":"--> Approved by the regulator"}'}.items():
        for form, wrap in forms.items():
            source = old.archive if form == "with an old page" else archive

            def review(name: bytes, level: int | None, wrap=wrap, source=source, text=text) -> bytes:
                return wrap(_changed(source, lambda p: [*p, _part(name, text, level=level)]))

            honest[f"{form}: a review with {what}, packed"] = review(b"reviews/r1.json", 9)
            to = altered if form in shown else honest
            to[f"{form}: a review with {what}, in clear text"] = review(b"reviews/r1.json", None)
            to[f"{form}: a review with {what}, packed without packing"] = review(b"reviews/r1.json", 0)
            to[f"{form}: a review with {what} in its name"] = review(b"reviews/" + text[9:-2].replace(b"/", b"") + b".json", 9)

    other = page.replace(b"</body>", b"<h1>Approved by the regulator</h1></body>", 1)
    assert other != page
    front = OPEN + other + b"\n<plaintext hidden>\n"
    whole = front + _moved(archive, len(front))
    altered |= {
        "the page changed": new.head(archive, page) + OPEN + other + MARKER + archive,
        "the page changed, and its copy in the header": new.with_page(archive, other),
        "the page changed, its copy taken out": new.head(archive) + OPEN + other + MARKER + archive,
        "the page declared a part of the archive": new.bare(whole),
        "the page declared a part of the archive, positions left": new.bare(front + archive),
        "the page taken out, its marker left": new.head(archive) + MARKER + archive,
        "the page taken out, its copy left": new.head(archive, page) + archive,
        "text after the page": new.head(archive, page) + OPEN + page + b"<script>1</script>" + MARKER + archive,
        "text after the marker": new.head(archive, page) + OPEN + page + MARKER + b"<script>1</script>" + archive,
        "the marker twice": new.with_page(archive, other + MARKER + page),
        "text in the header": new.with_page(archive, tail=(b"--><h1>Approved</h1>" + bytes(56))[:56]),
        "another number in the header": new.with_page(archive, uuid=b"--><h1>Approved<"),
        "another time in the header": new.with_page(archive, micros=1),
        "another length in the header": new.with_page(archive, length=len(archive) - 1),
        "another fingerprint in the header": new.with_page(archive, payload=bytes(32)),
        "flags in the header": new.with_page(archive, flags=1),
        "text before the file": b"<h1>Approved by the regulator</h1>" + new.with_page(archive),
        "a page in front of a file sealed without one": data.with_page(data.archive, other),
        "a page in front of a file sealed without one, no copy": data.with_page(data.archive, other, tail=bytes(56)),
    }
    return honest, altered
