"""ZIP 중앙 디렉터리 선검사(CR-006 H46, 후속 결정: zipfile과 같은 EOCD 위치 규칙, cd_size 바이트 상한, 연 뒤 항목 수)."""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path
from typing import IO, Any

import pytest

from registry.parsing.zipdir import (
    CD_ENTRY_MIN, EOCD_SIG, MAX_COMMENT, ZIP64_EOCD_SIG, ZIP64_LOCATOR_SIG, ZipDirectory, ZipDirectoryInvalid,
    ZipEntriesExceeded, cd_byte_cap, check_entries, check_member_count, check_start_dir, zip_directory,
)


def make_zip(names: list[str], *, comment: bytes = b"", prefix: bytes = b"") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, f"content of {name}")
        zf.comment = comment
    return prefix + buf.getvalue()


def start_dir(data: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.start_dir


def eocd(entries: int, cd_size: int, cd_offset: int = 0, comment: bytes = b"") -> bytes:
    return struct.pack("<4s4H2LH", EOCD_SIG, 0, 0, entries, entries, cd_size, cd_offset, len(comment)) + comment


def zip64_records(entries: int, cd_size: int, cd_offset: int, *, disks: int = 1) -> bytes:
    record = struct.pack("<4sQ2H2L4Q", ZIP64_EOCD_SIG, 44, 45, 45, 0, 0, entries, entries, cd_size, cd_offset)
    locator = struct.pack("<4sLQL", ZIP64_LOCATOR_SIG, 0, cd_offset + cd_size, disks)
    return record + locator


def test_normal_archive_matches_zipfile() -> None:
    data = make_zip(["a.md", "b/c.txt", "d.xlsx"])
    found = zip_directory(data)
    assert found.entries == 3 and found.cd_offset == start_dir(data)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert found.cd_size == sum(46 + len(i.filename.encode()) + len(i.extra) + len(i.comment) for i in zf.infolist())


def test_archive_with_comment_and_prepended_bytes() -> None:
    data = make_zip(["a.md"], comment="담당자 메모".encode(), prefix=b"junk" * 50)
    found = zip_directory(data)
    assert found.entries == 1 and found.cd_offset == start_dir(data)


def test_comment_with_a_fake_signature_uses_the_last_one_like_zipfile() -> None:
    real = make_zip(["a.md", "b.md"])
    fake = eocd(1, 46, comment=b"xy")
    data = real[:-2] + struct.pack("<H", len(fake)) + fake  # 주석 안에 가짜 EOCD(주석이 있어 끝 22바이트 규칙은 안 맞는다)
    endrec = zipfile._EndRecData(io.BytesIO(data))  # type: ignore[attr-defined]  # zipfile이 고르는 위치와 비교한다
    location = endrec[zipfile._ECD_LOCATION]  # type: ignore[attr-defined]
    assert location == len(real)  # 마지막 서명(rfind) = 가짜 EOCD의 시작
    found = zip_directory(data)
    assert (found.entries, found.cd_offset) == (1, location - 46)


def test_empty_archive() -> None:
    data = make_zip([])
    assert data[:4] == EOCD_SIG
    assert zip_directory(data) == ZipDirectory(entries=0, cd_size=0, cd_offset=0)


def test_zip64_records_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 1)  # 항목 2개부터 zip64 EOCD를 쓰게 한다
    data = make_zip(["a.md", "b.md", "c.md"])
    monkeypatch.undo()
    assert data[-22 - 20:-22][:4] == ZIP64_LOCATOR_SIG
    found = zip_directory(data)
    assert found.entries == 3 and found.cd_offset == start_dir(data)


def test_zip64_with_more_than_0xffff_entries() -> None:
    entries = 0x10000 + 5
    cd_size = entries * CD_ENTRY_MIN
    data = b"\x00" * cd_size + zip64_records(entries, cd_size, 0) + eocd(0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
    found = zip_directory(data)
    assert (found.entries, found.cd_size, found.cd_offset) == (entries, cd_size, 0)
    with pytest.raises(ZipEntriesExceeded) as exc:
        check_entries(found, max_entries=500, max_name_chars=1024)
    assert (exc.value.reason, exc.value.maximum, exc.value.actual) == ("entries", 500, entries)


def test_zip64_spanning_disks_is_invalid() -> None:
    data = b"\x00" * 46 + zip64_records(1, 46, 0, disks=2) + eocd(0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
    with pytest.raises(ZipDirectoryInvalid):
        zip_directory(data)


@pytest.mark.parametrize("data", [
    b"", b"PK\x05\x06", b"hello world " * 10,  # EOCD 없음·잘림
    make_zip(["a.md"])[:-5],  # EOCD가 잘렸다
    b"\x00" * 10 + eocd(1, 46),  # 중앙 디렉터리가 파일 앞으로 벗어난다
    b"\x00" * 92 + eocd(3, 92),  # 항목 수 > cd_size // 46
])
def test_invalid_directories(data: bytes) -> None:
    with pytest.raises(ZipDirectoryInvalid):
        zip_directory(data)


def test_path_input_reads_only_the_tail(tmp_path: Path) -> None:
    data = make_zip(["a.md", "b.md"], prefix=b"\x00" * 3_000_000)
    reads: list[int] = []

    class Counting(io.FileIO):
        def read(self, size: int = -1, /) -> bytes:  # type: ignore[override]
            chunk = super().read(size)
            reads.append(len(chunk))
            return chunk

    class CountingPath(type(Path())):  # type: ignore[misc]
        def open(self, mode: str = "r", *args: Any, **kwargs: Any) -> IO[Any]:  # type: ignore[override]
            return Counting(str(self), "rb")

    path = tmp_path / "big.zip"
    path.write_bytes(data)
    assert zip_directory(CountingPath(path)) == zip_directory(data)
    assert sum(reads) <= 22 + MAX_COMMENT + 22 + 20 + 56


def test_check_entries_boundaries() -> None:
    cap = cd_byte_cap(500, 1024)
    check_entries(ZipDirectory(entries=500, cd_size=cap, cd_offset=0), max_entries=500, max_name_chars=1024)
    with pytest.raises(ZipEntriesExceeded) as exc:
        check_entries(ZipDirectory(entries=501, cd_size=501 * 46, cd_offset=0), max_entries=500, max_name_chars=1024)
    assert (exc.value.reason, exc.value.actual) == ("entries", 501)
    with pytest.raises(ZipEntriesExceeded) as exc:
        check_entries(ZipDirectory(entries=1, cd_size=cap + 1, cd_offset=0), max_entries=500, max_name_chars=1024)
    assert (exc.value.reason, exc.value.maximum, exc.value.actual) == ("directory_bytes", cap, cap + 1)


def test_understated_entry_count_is_caught_after_opening() -> None:
    """EOCD 항목 수를 1로 적어도 zipfile은 cd_size만큼 돌며 항목을 만든다(while total < size_cd). 연 뒤 다시 센다."""
    data = bytearray(make_zip([f"f{i}.md" for i in range(30)]))
    data[-22 + 8:-22 + 12] = struct.pack("<2H", 1, 1)
    found = zip_directory(bytes(data))
    assert found.entries == 1
    check_entries(found, max_entries=10, max_name_chars=1024)  # 선검사는 통과한다(바이트 상한 안)
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as zf:
        count = len(zf.infolist())
    assert count == 30
    with pytest.raises(ZipEntriesExceeded):
        check_member_count(count, 10)
    check_member_count(10, 10)


# ---------------------------------------------------------------- zipfile과의 동등성(후속 R2)


def _zip64_small(monkeypatch: pytest.MonkeyPatch) -> bytes:
    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 1)
    data = make_zip(["a.md", "b.md", "c.md"])
    monkeypatch.undo()
    return data


def _xlsx_specs() -> list[bytes]:
    from registry.config import PROJECT_ROOT

    return [p.read_bytes() for p in sorted((PROJECT_ROOT / "data" / "specs").glob("*.xlsx"))]


EQUIVALENCE_FIXTURES = {
    "normal": lambda mp: make_zip(["a.md", "b/c.txt", "d.xlsx"]),
    "comment_prefix": lambda mp: make_zip(["a.md"], comment="담당자 메모".encode(), prefix=b"junk" * 50),
    "long_comment": lambda mp: make_zip(["a.md"], comment=b"c" * 60000),
    "empty": lambda mp: make_zip([]),
    "many": lambda mp: make_zip([f"f{i}.md" for i in range(300)]),
    "zip64": _zip64_small,
    **{f"spec_xlsx_{i}": (lambda mp, d=d: d) for i, d in enumerate(_xlsx_specs())},
}


@pytest.mark.parametrize("name", sorted(EQUIVALENCE_FIXTURES))
def test_precheck_matches_zipfile_end_record_and_start_dir(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """선검사가 읽은 항목 수·cd_size·EOCD 위치가 이 인터프리터의 zipfile._EndRecData와 같고, cd_offset이 ZipFile.start_dir과
    같다. 파이썬 패치로 zipfile 규칙이 바뀌면 여기서 먼저 깨진다(운영에서는 check_start_dir가 거부한다)."""
    data = EQUIVALENCE_FIXTURES[name](monkeypatch)
    endrec = zipfile._EndRecData(io.BytesIO(data))  # type: ignore[attr-defined]
    assert endrec is not None
    found = zip_directory(data)
    assert found.entries == endrec[zipfile._ECD_ENTRIES_TOTAL]  # type: ignore[attr-defined]
    assert found.cd_size == endrec[zipfile._ECD_SIZE]  # type: ignore[attr-defined]
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert found.cd_offset == zf.start_dir
        check_start_dir(zf.start_dir, found)


def test_check_start_dir_rejects_a_disagreement() -> None:
    directory = ZipDirectory(entries=1, cd_size=46, cd_offset=100)
    check_start_dir(100, directory)
    with pytest.raises(ZipDirectoryInvalid):
        check_start_dir(101, directory)
