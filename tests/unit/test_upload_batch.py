"""묶음 업로드 항목 규칙(CR-006 uploads/batch.py: H25·H28·H30·H31·H33). 순수 함수만 본다(압축·파일 시스템 없음)."""

from __future__ import annotations

import ast
import typing
import unicodedata

import pytest

from registry.config import PROJECT_ROOT, Settings, UploadSettings
from registry.uploads import batch as b
from registry.uploads.batch import BatchLimitExceeded, Entry, normalize_path, plan_entries
from registry.uploads.policy import ALLOWED_EXTENSIONS

RLO = chr(0x202E)  # 오른쪽-왼쪽 덮어쓰기
ZWSP = chr(0x200B)  # 영폭 공백
LS = chr(0x2028)  # 줄 구분자
FW_SLASH = chr(0xFF0F)
FW_BACKSLASH = chr(0xFF3C)
DIVISION_SLASH = chr(0x2215)
NFD_HAN = unicodedata.normalize("NFD", "한글")


@pytest.fixture
def upload(settings: Settings) -> UploadSettings:
    return settings.upload


def limited(upload: UploadSettings, **batch: int) -> UploadSettings:
    top = {k: batch.pop(k) for k in list(batch) if k in UploadSettings.model_fields}
    return upload.model_copy(update={**top, "batch": upload.batch.model_copy(update=batch)})


def entry(name: str, index: int = 0, *, size: int = 10, is_dir: bool = False, symlink: bool = False,
          encrypted: bool = False, compression_ok: bool = True) -> Entry:
    return Entry(index=index, name=name, is_dir=is_dir, is_symlink=symlink, encrypted=encrypted,
                 compression_ok=compression_ok, declared_size=size)


def entries(*names: str, size: int = 10) -> list[Entry]:
    return [entry(n, i, size=size) for i, n in enumerate(names)]


# ---------------------------------------------------------------- 계약과 같은 상수


def test_constants_match_their_literals() -> None:
    """계약 Literal과의 비교는 tests/unit/test_contracts.py(test_v4_literals_match_existing_domain_code)에 있다."""
    assert b.BATCH_KINDS == typing.get_args(b.BatchKind)
    assert b.BATCH_STATUSES == typing.get_args(b.BatchStatus)
    assert b.SKIP_REASONS == typing.get_args(b.SkipReason)
    assert len(b.SKIP_REASONS) == 12


def test_batch_module_knows_neither_filesystem_nor_zipfile() -> None:
    tree = ast.parse((PROJECT_ROOT / "src" / "registry" / "uploads" / "batch.py").read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not names & {"zipfile", "os", "pathlib", "shutil", "io", "tempfile"}, names


# ---------------------------------------------------------------- 경로 정규화(H28)


@pytest.mark.parametrize(("name", "expected"), [
    ("a/b.md", "a/b.md"),
    ("a\\b.md", "a/b.md"),
    ("./a//b.md", "a/b.md"),
    ("a/./b.md", "a/b.md"),
    ("../a.md", None),
    ("a/../b.md", None),
    ("a/..", None),
    ("/a.md", None),
    ("\\a.md", None),
    ("C:/a.md", None),
    ("C:a.md", None),
    ("\\\\srv\\share\\a.md", None),
    ("//srv/share/a.md", None),
    ("a.md:x", None),
    ("a/b:c/d.md", None),
    ("a\x00b.md", None),
    ("a\nb.md", None),
    ("a\x7fb.md", None),
    (f"spec{RLO}dm.txt", None),
    (f"a{ZWSP}.md", None),
    (f"a{LS}b.md", None),
    (f"a{chr(0x3164)}.md", None),  # 한글 채움 문자(text_safety.HIDDEN_CHARS)
    (f"a{FW_SLASH}b.md", None),
    (f"a{FW_BACKSLASH}b.md", None),
    (f"a{DIVISION_SLASH}b.md", None),
    (f"a{chr(0x2044)}b.md", None),
    (f"a{chr(0x29F8)}b.md", None),
    (f"{NFD_HAN}/{NFD_HAN}.md", "한글/한글.md"),
    ("CON.md", "CON.md"),
    ("dir/NUL.txt", "dir/NUL.txt"),
    ("a.md.", "a.md."),
    ("a.md ", "a.md "),
    ("", None),
    ("./", None),
    ("폴더 이름/사양서 1.md", "폴더 이름/사양서 1.md"),
])
def test_normalize_path(name: str, expected: str | None) -> None:
    assert normalize_path(name, 1024) == expected


def test_normalize_path_length_boundary() -> None:
    name = "d/" + "a" * 5 + ".md"  # 10자
    assert normalize_path(name, 10) == name
    assert normalize_path(name, 9) is None
    assert normalize_path("./" + name, 10) == name  # 정규화한 뒤의 길이


def test_masked_name_replaces_category_c_and_truncates() -> None:
    assert b.masked_name(f"../a{RLO}\x00.md", 1024) == "../a??.md"
    assert b.masked_name("x" * 20, 5) == "xxxxx"


# ---------------------------------------------------------------- 건너뜀 이유(H30·H31)


SKIP_CASES: list[tuple[Entry, str]] = [
    (entry("../x.md"), "unsafe_path"),
    (entry("__MACOSX/._a.md"), "system_file"),
    (entry("a/.DS_Store"), "system_file"),
    (entry("Thumbs.db"), "system_file"),
    (entry("sub/DESKTOP.INI"), "system_file"),
    (entry("._a.md"), "system_file"),
    (entry(".git/config.md"), "system_file"),
    (entry("~$b.xlsx"), "system_file"),
    (entry("link.md", symlink=True), "symlink"),
    (entry("secret.md", encrypted=True), "encrypted"),
    (entry("bz.md", compression_ok=False), "unsupported_compression"),
    (entry("inner.zip"), "nested_archive"),
    (entry("inner.tar"), "nested_archive"),
    (entry("inner.GZ"), "nested_archive"),
    (entry("inner.7z"), "nested_archive"),
    (entry("spec.docx"), "unsupported_type"),
    (entry("a.md."), "unsupported_type"),
    (entry("a.md "), "unsupported_type"),
    (entry("noext"), "unsupported_type"),
    (entry("d/" + "n" * 253 + ".md"), "name_too_long"),  # 마지막 조각 256자
    (entry("big.md", size=5_000_001), "too_large"),
]


@pytest.mark.parametrize(("item", "reason"), SKIP_CASES, ids=[f"{r}:{e.name[:20]}" for e, r in SKIP_CASES])
def test_skip_reasons(item: Entry, reason: str, upload: UploadSettings) -> None:
    plan = plan_entries([item, entry("ok.md", 1)], upload)
    assert [(s.index, s.reason) for s in plan.skipped] == [(0, reason)]
    assert [p for _, p in plan.accepted] == ["ok.md"]


def test_every_skip_reason_is_reachable(upload: UploadSettings) -> None:
    plan_reasons = {r for _, r in SKIP_CASES} | {"duplicate_path"}
    content = {b.check_content("a.md", b"x" * (upload.max_bytes + 1), upload), b.check_content("a.md", b"", upload),
               b.check_content("a.xlsx", b"not a zip", upload)}
    assert plan_reasons | content == set(b.SKIP_REASONS)


def test_name_length_boundary(upload: UploadSettings) -> None:
    ok = "d/" + "n" * (upload.max_name_chars - 3) + ".md"  # 마지막 조각 255자
    plan = plan_entries([entry(ok)], upload)
    assert [p for _, p in plan.accepted] == [ok]


def test_xlsx_is_a_document_and_zip_is_nested(upload: UploadSettings) -> None:
    plan = plan_entries(entries("book.xlsx", "inner.zip"), upload)
    assert [p for _, p in plan.accepted] == ["book.xlsx"]
    assert [s.reason for s in plan.skipped] == ["nested_archive"]
    assert "xlsx" not in b.NESTED_ARCHIVE_EXTENSIONS and set(ALLOWED_EXTENSIONS) == {"md", "txt", "xlsx", "csv", "pdf"}


def test_directories_are_ignored_but_counted(upload: UploadSettings) -> None:
    items = [entry("a/", 0, size=0, is_dir=True), entry("a/x.md", 1)]
    plan = plan_entries(items, upload)
    assert plan.skipped == [] and [p for _, p in plan.accepted] == ["a/x.md"]
    with pytest.raises(BatchLimitExceeded) as caught:
        plan_entries(items, limited(upload, max_zip_entries=1, max_members=1))
    assert (caught.value.limit, caught.value.maximum, caught.value.actual) == ("entries", 1, 2)


def test_duplicates_by_case_and_nfc_are_all_skipped(upload: UploadSettings) -> None:
    nfc = unicodedata.normalize("NFC", "한글.md")
    items = entries("Spec.md", "spec.MD", f"{NFD_HAN}.md", nfc, "other.md", "a/dup.md", "a\\dup.md")
    plan = plan_entries(items, upload)
    assert [(s.index, s.path, s.reason) for s in plan.skipped] == [
        (0, "Spec.md", "duplicate_path"), (1, "spec.MD", "duplicate_path"), (2, nfc, "duplicate_path"),
        (3, nfc, "duplicate_path"), (5, "a/dup.md", "duplicate_path"), (6, "a/dup.md", "duplicate_path"),
    ]
    assert [p for _, p in plan.accepted] == ["other.md"]


def test_duplicate_wins_over_other_reasons(upload: UploadSettings) -> None:
    """같은 경로가 둘이면 하나가 다른 이유(심볼릭 링크)로 빠져도 남은 하나를 고르지 않는다."""
    plan = plan_entries([entry("a.md", 0), entry("A.md", 1, symlink=True)], upload)
    assert plan.accepted == [] and {s.reason for s in plan.skipped} == {"duplicate_path"}


@pytest.mark.parametrize("names", [
    ("d/spec.md", "d./spec.md"),  # 폴더 조각 끝의 점
    ("d/spec.md", "d /spec.md"),  # 폴더 조각 끝의 공백
    ("spec.md", "spec.md."),  # 파일 이름 끝의 점: 한쪽은 확장자로 unsupported_type이지만 풀면 spec.md를 덮는다
    ("spec.md", "spec.md . "),
    ("a/spec.md", "a/.../spec.md"),  # 점만 있는 조각은 풀면 사라진다
    ("a_b.md", "a?b.md"),  # Windows 금지 문자는 풀 때 '_'가 된다
])
def test_paths_that_extract_to_the_same_windows_file_are_all_skipped(names: tuple[str, str],
                                                                     upload: UploadSettings) -> None:
    """H31: 같은 이름 항목 밀반입. Windows는 조각 끝의 점·공백을 지우고 금지 문자를 바꿔 풀므로 둘 중 무엇이 남을지 도구마다 다르다."""
    plan = plan_entries(entries(*names), upload)
    assert plan.accepted == []
    assert [(s.index, s.reason) for s in plan.skipped] == [(0, "duplicate_path"), (1, "duplicate_path")]


def test_same_content_different_names_are_both_accepted(upload: UploadSettings) -> None:
    plan = plan_entries(entries("a.md", "b.md"), upload)
    assert [p for _, p in plan.accepted] == ["a.md", "b.md"]


def test_accepted_are_in_casefold_path_order_and_skipped_in_original_order(upload: UploadSettings) -> None:
    plan = plan_entries(entries("b/z.md", "x.docx", "B/a.md", "a.txt", "y.docx", "C.md"), upload)
    assert [p for _, p in plan.accepted] == ["a.txt", "B/a.md", "b/z.md", "C.md"]
    assert [s.index for s in plan.skipped] == [1, 4]


# ---------------------------------------------------------------- 상한(H25)


def test_member_limit_boundary(upload: UploadSettings) -> None:
    small = limited(upload, max_members=2)
    assert len(plan_entries(entries("a.md", "b.md", "x.docx"), small).accepted) == 2  # 건너뛴 것은 세지 않는다
    with pytest.raises(BatchLimitExceeded) as caught:
        plan_entries(entries("a.md", "b.md", "c.md"), small)
    assert (caught.value.limit, caught.value.maximum, caught.value.actual) == ("members", 2, 3)


def test_declared_unpacked_sum_boundary(upload: UploadSettings) -> None:
    small = limited(upload, max_unpacked_bytes=20)
    assert len(plan_entries(entries("a.md", "b.md", size=10), small).accepted) == 2
    with pytest.raises(BatchLimitExceeded) as caught:
        plan_entries([entry("a.md", 0, size=10), entry("b.md", 1, size=11)], small)
    assert (caught.value.limit, caught.value.maximum, caught.value.actual) == ("unpacked_bytes", 20, 21)


def test_skipped_sizes_do_not_count_toward_the_sum(upload: UploadSettings) -> None:
    small = limited(upload, max_unpacked_bytes=20)
    plan = plan_entries([entry("a.md", 0, size=20), entry("big.docx", 1, size=10_000)], small)
    assert len(plan.accepted) == 1


def test_read_budget_shrinks_with_the_remaining_sum(upload: UploadSettings) -> None:
    small = limited(upload, max_bytes=100, max_unpacked_bytes=250)
    assert b.read_budget(small, 0) == 101
    assert b.read_budget(small, 200) == 51
    assert b.read_budget(small, 250) == 1


def test_check_read(upload: UploadSettings) -> None:
    small = limited(upload, max_bytes=100, max_unpacked_bytes=250)
    assert b.check_read(small, 0, b"x" * 100) is None
    assert b.check_read(small, 0, b"x" * 101) == "too_large"
    assert b.check_read(small, 200, b"x" * 50) is None  # 합계와 같음은 통과
    with pytest.raises(BatchLimitExceeded) as caught:
        b.check_read(small, 200, b"x" * 51)
    assert (caught.value.limit, caught.value.maximum, caught.value.actual) == ("unpacked_bytes", 250, 251)


def test_check_content(upload: UploadSettings) -> None:
    assert b.check_content("a/b.md", b"text", upload) is None
    assert b.check_content("a/b.md", b"", upload) == "empty"
    assert b.check_content("a/b.XLSX", b"PK\x03\x04rest", upload) is None
    assert b.check_content("a/b.xlsx", b"plain", upload) == "not_xlsx"
    assert b.check_content("a/b.txt", b"x" * (upload.max_bytes + 1), upload) == "too_large"


# ---------------------------------------------------------------- 묶음 이름(H33)


def test_batch_name() -> None:
    assert b.batch_name("archive", "꾸러미.zip", ["a.md"]) == "꾸러미.zip"
    assert b.batch_name("folder", None, ["specs/a.md", "specs/sub/b.txt"]) == "specs"
    assert b.batch_name("folder", None, ["specs/a.md", "other/b.md"]) == b.FOLDER_FALLBACK_NAME
    assert b.batch_name("folder", None, ["specs/a.md", "b.md"]) == b.FOLDER_FALLBACK_NAME
    assert b.batch_name("folder", None, []) == b.FOLDER_FALLBACK_NAME
