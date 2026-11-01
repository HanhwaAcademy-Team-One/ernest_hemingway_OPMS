"""묶음 업로드의 압축 읽기(CR-006 uploads/archive.py: H29·H30·H46·H47). 압축은 테스트 안에서 zipfile로 만들고 바이트를 꾸민다."""

from __future__ import annotations

import io
import random
import stat
import struct
import zipfile

import pytest

from registry.config import Settings, UploadSettings
from registry.parsing.zipdir import ZipDirectory, zip_directory
from registry.uploads import archive as zips
from registry.uploads.archive import ArchiveInvalid
from registry.uploads.batch import BatchLimitExceeded

CD_SIG = b"PK\x01\x02"
LOCAL_SIG = b"PK\x03\x04"
HAN = "한글"


@pytest.fixture
def upload(settings: Settings) -> UploadSettings:
    return settings.upload


def make_zip(members: list[tuple[str | zipfile.ZipInfo, bytes]], *, comment: bytes = b"",
             compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, data in members:
            zf.writestr(name, data)
        zf.comment = comment
    return buf.getvalue()


def rename_bytes(data: bytes, placeholder: str, raw: bytes, *, utf8_flag: bool = False) -> bytes:
    """ASCII 자리 이름을 같은 길이의 원래 바이트로 바꾼다(지역 머리와 중앙 디렉터리 둘 다). utf8_flag면 CD 플래그 0x800을 세운다."""
    assert len(placeholder.encode()) == len(raw)
    out = data.replace(placeholder.encode(), raw)
    if utf8_flag:
        at = out.index(CD_SIG)
        (flags,) = struct.unpack_from("<H", out, at + 8)
        out = out[:at + 8] + struct.pack("<H", flags | zips.FLAG_UTF8) + out[at + 10:]
    return out


def patch_cd_u16(data: bytes, offset: int, value: int) -> bytes:
    at = data.index(CD_SIG)
    return data[:at + offset] + struct.pack("<H", value) + data[at + offset + 2:]


def patch_cd_u32(data: bytes, offset: int, value: int) -> bytes:
    at = data.index(CD_SIG)
    return data[:at + offset] + struct.pack("<I", value) + data[at + offset + 4:]


def opened(data: bytes, upload: UploadSettings) -> zipfile.ZipFile:
    return zips.open_archive(data, zips.check_directory(data, upload), upload)


def names_of(data: bytes, upload: UploadSettings) -> list[str]:
    return [e.name for e in zips.entries_of(opened(data, upload))]


# ---------------------------------------------------------------- 이름 해석(H29)


def test_utf8_flag_name_is_used_as_is(upload: UploadSettings) -> None:
    data = make_zip([(f"{HAN}/사양.md", b"x")])
    assert zipfile.ZipFile(io.BytesIO(data)).infolist()[0].flag_bits & zips.FLAG_UTF8
    assert names_of(data, upload) == [f"{HAN}/사양.md"]


def test_cp949_name_without_flag(upload: UploadSettings) -> None:
    raw = f"{HAN}.md".encode("cp949")
    data = rename_bytes(make_zip([("X" * (len(raw) - 3) + ".md", b"x")]), "X" * (len(raw) - 3) + ".md", raw)
    assert names_of(data, upload) == [f"{HAN}.md"]


def test_utf8_name_without_flag(upload: UploadSettings) -> None:
    raw = f"{HAN}.md".encode()
    placeholder = "Y" * (len(raw) - 3) + ".md"
    data = rename_bytes(make_zip([(placeholder, b"x")]), placeholder, raw)
    assert names_of(data, upload) == [f"{HAN}.md"]


def test_undecodable_name_keeps_the_cp437_reading(upload: UploadSettings) -> None:
    raw = b"\x80\xff.md"
    data = rename_bytes(make_zip([("ZZ.md", b"x")]), "ZZ.md", raw)
    assert names_of(data, upload) == [raw.decode("cp437")]


def test_backslash_name_comes_from_orig_filename(upload: UploadSettings) -> None:
    data = rename_bytes(make_zip([("aQb.md", b"x")]), "aQb.md", b"a\\b.md")
    assert names_of(data, upload) == ["a\\b.md"]  # Windows의 zipfile이 filename을 a/b.md로 바꿔도 원래 이름


def test_utf8_flag_with_non_utf8_name_is_invalid(upload: UploadSettings) -> None:
    raw = f"{HAN}.md".encode("cp949")
    placeholder = "W" * (len(raw) - 3) + ".md"
    data = rename_bytes(make_zip([(placeholder, b"x")]), placeholder, raw, utf8_flag=True)
    with pytest.raises(ArchiveInvalid) as caught:
        opened(data, upload)
    assert caught.value.reason == "UnicodeDecodeError"


# ---------------------------------------------------------------- 속성(H30)


def info(name: str, *, system: int = 3, mode: int = 0) -> zipfile.ZipInfo:
    item = zipfile.ZipInfo(name)
    item.create_system = system
    item.external_attr = mode << 16
    return item


def test_symlink_only_for_unix_entries(upload: UploadSettings) -> None:
    link = stat.S_IFLNK | 0o777
    data = make_zip([(info("unix.md", mode=link), b"target"), (info("dos.md", system=0, mode=link), b"x"),
                     (info("plain.md", mode=stat.S_IFREG | 0o644), b"x")])
    entries = zips.entries_of(opened(data, upload))
    assert [(e.name, e.is_symlink) for e in entries] == [("unix.md", True), ("dos.md", False), ("plain.md", False)]


def test_encrypted_flag_and_directories(upload: UploadSettings) -> None:
    data = make_zip([("secret.md", b"x"), ("dir/", b""), ("dir/a.md", b"x")])
    (flags,) = struct.unpack_from("<H", data, data.index(CD_SIG) + 8)
    data = patch_cd_u16(data, 8, flags | zips.FLAG_ENCRYPTED)  # zipfile은 쓸 때 플래그를 지우므로 첫 CD 항목에 직접 세운다
    entries = zips.entries_of(opened(data, upload))
    assert [(e.name, e.encrypted, e.is_dir) for e in entries] == [
        ("secret.md", True, False), ("dir/", False, True), ("dir/a.md", False, False)]


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_bzip2_and_lzma_are_unsupported_compression(method: int, upload: UploadSettings) -> None:
    entries = zips.entries_of(opened(make_zip([("a.md", b"text")], compression=method), upload))
    assert [e.compression_ok for e in entries] == [False]


def test_aes_method_99_is_unsupported_compression(upload: UploadSettings) -> None:
    data = patch_cd_u16(make_zip([("a.md", b"text")], compression=zipfile.ZIP_STORED), 10, 99)
    entries = zips.entries_of(opened(data, upload))
    assert [(e.compression_ok, e.declared_size) for e in entries] == [(False, 4)]
    with pytest.raises(ArchiveInvalid):  # 읽으면 NotImplementedError → ArchiveInvalid
        zips.read_member(opened(data, upload), 0, 100)


def test_stored_and_deflated_are_supported(upload: UploadSettings) -> None:
    for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        entries = zips.entries_of(opened(make_zip([("a.md", b"text")], compression=method), upload))
        assert [e.compression_ok for e in entries] == [True]


# ---------------------------------------------------------------- 읽기(H25)


def test_read_member_stops_at_the_budget(upload: UploadSettings) -> None:
    archive = opened(make_zip([("a.md", b"0123456789")]), upload)
    assert zips.read_member(archive, 0, 4) == b"0123"
    assert zips.read_member(archive, 0, 11) == b"0123456789"


def test_false_declared_size_is_invalid(upload: UploadSettings) -> None:
    data = make_zip([("a.md", b"0123456789" * 10)])
    data = patch_cd_u32(data, 24, 5)  # 중앙 디렉터리의 해제 크기를 거짓으로 작게
    archive = opened(data, upload)
    assert zips.entries_of(archive)[0].declared_size == 5
    with pytest.raises(ArchiveInvalid) as caught:
        zips.read_member(archive, 0, 1000)
    assert caught.value.reason == "BadZipFile"


def test_empty_archive_opens(upload: UploadSettings) -> None:
    data = make_zip([])
    assert data.startswith(zips.EMPTY_ZIP_MAGIC) and zips.has_zip_magic(data)
    assert zips.entries_of(opened(data, upload)) == []


def test_magic() -> None:
    assert zips.has_zip_magic(make_zip([("a.md", b"x")]))
    assert not zips.has_zip_magic(b"plain text")


# ---------------------------------------------------------------- EOCD 선검사·연 뒤 검사(H46, 후속 결정)


def limited(upload: UploadSettings, entries: int) -> UploadSettings:
    return upload.model_copy(update={"max_zip_entries": entries})


def test_entry_limit_before_opening(upload: UploadSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    data = make_zip([(f"{i}.md", b"x") for i in range(3)])

    def no_open(*_: object, **__: object) -> None:
        raise AssertionError("ZipFile을 열면 안 된다")

    monkeypatch.setattr(zipfile, "ZipFile", no_open)
    with pytest.raises(BatchLimitExceeded) as caught:
        zips.check_directory(data, limited(upload, 2))
    assert (caught.value.limit, caught.value.maximum, caught.value.actual) == ("entries", 2, 3)
    assert zips.check_directory(data, limited(upload, 3)).entries == 3  # 같음은 통과


def test_missing_eocd_is_invalid(upload: UploadSettings) -> None:
    with pytest.raises(ArchiveInvalid) as caught:
        zips.check_directory(b"PK\x03\x04" + b"\x00" * 40, upload)
    assert caught.value.reason == "directory"


def test_oversized_directory_bytes_is_invalid(upload: UploadSettings) -> None:
    small = upload.model_copy(update={"max_zip_entries": 1, "batch": upload.batch.model_copy(
        update={"max_path_chars": 1, "max_members": 1})})
    data = make_zip([("a" * 700 + ".md", b"x")])  # 항목 하나지만 중앙 디렉터리가 1 × (46 + 4 + 512)바이트를 넘는다
    with pytest.raises(ArchiveInvalid) as caught:
        zips.check_directory(data, small)
    assert caught.value.reason == "directory_bytes"


def test_understated_entry_count_is_caught_after_opening(upload: UploadSettings) -> None:
    data = make_zip([(f"{i}.md", b"x") for i in range(3)])
    at = data.rindex(b"PK\x05\x06")
    data = data[:at + 8] + struct.pack("<HH", 2, 2) + data[at + 12:]  # EOCD 항목 수를 2로 거짓 기록
    directory = zips.check_directory(data, limited(upload, 2))
    with pytest.raises(BatchLimitExceeded) as caught:
        zips.open_archive(data, directory, limited(upload, 2))
    assert (caught.value.limit, caught.value.actual) == ("entries", 3)


def test_start_dir_must_equal_the_precheck_offset(upload: UploadSettings) -> None:
    data = make_zip([("a.md", b"x")])
    directory = zips.check_directory(data, upload)
    shifted = ZipDirectory(entries=directory.entries, cd_size=directory.cd_size, cd_offset=directory.cd_offset + 1)
    with pytest.raises(ArchiveInvalid) as caught:
        zips.open_archive(data, shifted, upload)
    assert caught.value.reason == "start_dir"


@pytest.mark.parametrize("data", [
    make_zip([("a.md", b"x"), ("b/c.txt", b"y" * 1000)]),
    make_zip([("a.md", b"x")], comment=b"archive note"),
    b"prefix bytes" + make_zip([("a.md", b"x")]),
    make_zip([]),
], ids=["plain", "comment", "prepended", "empty"])
def test_precheck_matches_zipfile_end_record(data: bytes, upload: UploadSettings) -> None:
    """선검사와 zipfile(_EndRecData·start_dir)이 같은 디렉터리를 본다(파이썬 패치로 규칙이 바뀌면 여기서 잡는다)."""
    end = zipfile._EndRecData(io.BytesIO(data))  # type: ignore[attr-defined]  # 비공개 함수와의 동등성이 이 테스트의 목적
    directory = zip_directory(data)
    assert (directory.entries, directory.cd_size) == (end[zipfile._ECD_ENTRIES_TOTAL], end[zipfile._ECD_SIZE])  # type: ignore[attr-defined]
    assert opened(data, upload).start_dir == directory.cd_offset


# ---------------------------------------------------------------- 손상 퍼징(H47)


def sample_archive() -> bytes:
    book = make_zip([("[Content_Types].xml", b"<Types/>"), ("xl/workbook.xml", b"<workbook/>")])
    return make_zip([("specs/a.md", b"# Hex bolt\nThread: M8\n" * 20), ("specs/b.txt", "규격: M10".encode("cp949")),
                     ("specs/book.xlsx", book), ("specs/sub/", b""),
                     (info("specs/link.md", mode=stat.S_IFLNK | 0o777), b"a.md")])


def corrupt(data: bytes, rng: random.Random) -> bytes:
    out = bytearray(data)
    kind = rng.randrange(4)
    if kind == 0:  # 바이트 뒤집기
        for _ in range(rng.randint(1, 8)):
            out[rng.randrange(len(out))] ^= 1 << rng.randrange(8)
    elif kind == 1:  # 구간 지우기
        start = rng.randrange(len(out))
        del out[start:start + rng.randint(1, 64)]
    elif kind == 2:  # 잘라내기
        del out[rng.randrange(1, len(out)):]
    else:  # 헤더 필드 덮어쓰기(중앙 디렉터리·지역 머리·EOCD 중 하나의 무작위 위치)
        sigs = [i for sig in (CD_SIG, LOCAL_SIG, b"PK\x05\x06") for i in range(len(out)) if out.startswith(sig, i)]
        at = rng.choice(sigs) + rng.randrange(4, 30)
        width = rng.choice((2, 4))
        out[at:at + width] = rng.randbytes(width)[:max(0, len(out) - at)]
    return bytes(out)


def walk(data: bytes, upload: UploadSettings) -> None:
    directory = zips.check_directory(data, upload)
    archive = zips.open_archive(data, directory, upload)
    with archive:
        for entry in zips.entries_of(archive):
            if not entry.is_dir and entry.compression_ok and not entry.encrypted:
                zips.read_member(archive, entry.index, upload.max_bytes + 1)


def test_corruption_fuzz_yields_success_or_known_errors(upload: UploadSettings) -> None:
    rng = random.Random(20261101)
    base = sample_archive()
    walk(base, upload)
    outcomes: dict[str, int] = {}
    for _ in range(200):
        try:
            walk(corrupt(base, rng), upload)
            outcome = "ok"
        except (ArchiveInvalid, BatchLimitExceeded) as exc:
            outcome = type(exc).__name__
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    assert set(outcomes) <= {"ok", "ArchiveInvalid", "BatchLimitExceeded"}
    assert outcomes.get("ArchiveInvalid", 0) > 0  # 손상이 실제로 잡힌다
