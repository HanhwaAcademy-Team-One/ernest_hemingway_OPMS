"""묶음 업로드 웹 API(CR-006 A-26·A-27·A-28, 설계 가번호 A-25~A-27). 동기 실행기 TestClient(tests/api_util)로 실제 라우트를 부른다."""

from __future__ import annotations

import hashlib
import io
import stat
import struct
import zipfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from registry.api import batches
from registry.api.app import create_app
from registry.config import Settings
from registry.contracts import UploadBatchView
from registry.sources.store import archive_key
from registry.uploads.batch import Entry
from tests.api_util import SPECS, Api, ApiFactory, api_factory

BATCHES = "/api/v1/upload-batches"
OFFICE = b"PK\x03\x04" + b"\x00" * 20  # 묶음은 xlsx를 열지 않고 매직만 본다(H27)


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def make_zip(members: list[tuple[str | zipfile.ZipInfo, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


def post_archive(api: Api, data: bytes, name: str = "꾸러미.zip", **form: Any) -> Response:
    return api.client.post(BATCHES, files=[("archive", (name, data, "application/zip"))], data=form)


def post_folder(api: Api, members: list[tuple[str, bytes]], *, names: list[str] | None = None,
                **form: Any) -> Response:
    names = names or [p.replace("\\", "/").rsplit("/", 1)[-1] for p, _ in members]
    files = [("files", (n, data, "application/octet-stream")) for n, (_, data) in zip(names, members, strict=True)]
    return api.client.post(BATCHES, files=files, data={"paths": [p for p, _ in members], **form})


def error(res: Response) -> dict[str, Any]:
    body: dict[str, Any] = res.json()["error"]
    return body


def with_settings(api: Api, settings: Settings) -> Api:
    svc = replace(api.services, settings=settings)
    api.client.app.state.services = svc  # type: ignore[attr-defined]
    return Api(client=api.client, services=svc)


def batch_limits(api: Api, **values: int) -> Api:
    conf = api.services.settings
    top = {k: values.pop(k) for k in list(values) if k in ("max_bytes", "max_zip_entries", "max_name_chars")}
    upload = conf.upload.model_copy(update={**top, "batch": conf.upload.batch.model_copy(update=values)})
    return with_settings(api, conf.model_copy(update={"upload": upload}))


def written(api: Api) -> tuple[int, list[str], int]:
    """(문서 수, 보관소 키, 묶음 수). 거부된 요청이 아무것도 남기지 않았는지 본다."""
    sources = api.services.ctx.sources
    assert sources is not None
    return (api.ops.list_documents(status=None, page=1, size=100)[1], sorted(sources.keys()),
            len(api.ops.list_upload_batches()))


NOTHING = (0, [], 0)


def symlink(name: str) -> zipfile.ZipInfo:
    item = zipfile.ZipInfo(name)
    item.create_system = 3
    item.external_attr = (stat.S_IFLNK | 0o777) << 16
    return item


MIXED: list[tuple[str | zipfile.ZipInfo, bytes]] = [
    ("specs/b.md", b"# B"),
    ("specs/a.txt", b"Item: A"),
    ("__MACOSX/specs/._b.md", b"apple"),
    ("specs/.DS_Store", b"ds"),
    ("specs/~$book.xlsx", b"lock"),
    ("specs/book.xlsx", OFFICE),
    ("specs/drawing.pdf", b"%PDF"),
    ("specs/inner.zip", b"PK\x05\x06" + b"\x00" * 18),
    ("../escape.md", b"x"),
    ("specs/Dup.md", b"one"),
    ("specs/dup.md", b"two"),
    ("specs/CON.md", b"# CON"),
    ("specs/a.md.", b"dot"),
    ("specs/sub/", b""),
    (symlink("specs/link.md"), b"b.md"),
    ("specs/empty.txt", b""),
    ("specs/fake.xlsx", b"not a zip"),
]


# ---------------------------------------------------------------- A-26 압축


def test_archive_registers_supported_members_and_reports_skips(api: Api) -> None:
    data = make_zip(MIXED)
    res = post_archive(api, data, supplier="SupplierA")
    assert res.status_code == 201, res.text
    view = UploadBatchView.model_validate(res.json())
    assert (view.kind, view.filename, view.status, view.supplier, view.archive_stored) == (
        "archive", "꾸러미.zip", "complete", "SupplierA", True)
    assert [d.relative_path for d in view.documents] == ["specs/a.txt", "specs/b.md", "specs/book.xlsx",
                                                         "specs/CON.md"]
    assert [d.filename for d in view.documents] == ["a.txt", "b.md", "book.xlsx", "CON.md"]
    assert {d.status for d in view.documents} == {"uploaded"}  # 처리 시작은 하지 않는다(H34)
    assert {(d.batch.batch_id, d.batch.kind) for d in view.documents if d.batch} == {(view.batch_id, "archive")}
    assert [(s.path, s.reason) for s in view.skipped] == [
        ("__MACOSX/specs/._b.md", "system_file"), ("specs/.DS_Store", "system_file"),
        ("specs/~$book.xlsx", "system_file"), ("specs/drawing.pdf", "unsupported_type"),
        ("specs/inner.zip", "nested_archive"), ("../escape.md", "unsafe_path"),
        ("specs/Dup.md", "duplicate_path"), ("specs/dup.md", "duplicate_path"),
        ("specs/a.md.", "unsupported_type"), ("specs/link.md", "symlink"),
        ("specs/empty.txt", "empty"), ("specs/fake.xlsx", "not_xlsx"),
    ]
    sources = api.services.ctx.sources
    assert sources is not None
    stored = api.ops.get_upload_batch(view.batch_id)
    assert stored is not None and stored["storage_key"] == archive_key(view.batch_id)
    assert stored["sha256"] == hashlib.sha256(data).hexdigest() and stored["member_count"] == 4
    assert sources.local_path(archive_key(view.batch_id)).read_bytes() == data
    for doc in view.documents:
        row = api.ops.get_source_doc(doc.doc_id)
        assert row is not None and row["supplier"] == "SupplierA" and row["supplier_part_no"] is None
        assert row["storage_key"] == f"{doc.doc_id}.{doc.filename.rsplit('.', 1)[1].lower()}"


def test_batch_documents_appear_in_the_list_and_can_be_processed(api: Api) -> None:
    view = post_archive(api, make_zip([("a.txt", b"Item: A"), ("b.md", b"# B")])).json()
    listed = api.client.get("/api/v1/documents").json()["items"]
    assert {(d["relative_path"], d["batch"]["batch_id"]) for d in listed} == {
        ("a.txt", view["batch_id"]), ("b.md", view["batch_id"])}
    assert api.process(view["documents"][0]["doc_id"]).status_code == 202  # A-02는 화면이 문서마다 부른다


def test_same_content_under_different_names_is_registered_twice(api: Api) -> None:
    res = post_archive(api, make_zip([("a.md", b"same"), ("b.md", b"same")]))
    assert res.status_code == 201 and len(res.json()["documents"]) == 2


# ---------------------------------------------------------------- A-26 폴더


def test_folder_upload_uses_the_shared_first_segment(api: Api) -> None:
    res = post_folder(api, [("사양서/a.md", b"# A"), ("사양서/sub/b.txt", b"B"), ("사양서/.hidden.md", b"h")])
    assert res.status_code == 201, res.text
    view = res.json()
    assert (view["kind"], view["filename"], view["archive_stored"]) == ("folder", "사양서", False)
    assert [d["relative_path"] for d in view["documents"]] == ["사양서/a.md", "사양서/sub/b.txt"]
    assert view["skipped"] == [{"path": "사양서/.hidden.md", "reason": "system_file"}]
    assert written(api)[1:] == (sorted(f"{d['doc_id']}.{d['filename'].rsplit('.', 1)[1]}"
                                       for d in view["documents"]), 1)  # 폴더는 압축 원본이 없다


def test_folder_too_large_member_is_skipped(api: Api) -> None:
    api = batch_limits(api, max_bytes=10)
    res = post_folder(api, [("f/a.md", b"small"), ("f/b.md", b"x" * 11)])
    assert res.status_code == 201, res.text
    assert res.json()["skipped"] == [{"path": "f/b.md", "reason": "too_large"}]


def test_folder_name_mismatch_and_count_mismatch(api: Api) -> None:
    res = post_folder(api, [("f/a.md", b"A"), ("f/b.md", b"B")], names=["a.md", "other.md"])
    assert res.status_code == 422 and error(res)["details"] == {"reason": "path_name_mismatch", "index": 1}
    files = [("files", ("a.md", b"A")), ("files", ("b.md", b"B"))]
    res = api.client.post(BATCHES, files=files, data={"paths": ["f/a.md"]})
    assert res.status_code == 422 and error(res)["details"]["reason"] == "paths_mismatch"
    assert written(api) == NOTHING


def test_folder_part_count_over_entries_is_413_before_reading(api: Api) -> None:
    api = batch_limits(api, max_zip_entries=2, max_members=2)
    res = post_folder(api, [("f/a.md", b"A"), ("f/b.md", b"B"), ("f/c.md", b"C")])
    assert res.status_code == 413 and error(res)["code"] == "ARCHIVE_LIMIT"
    assert error(res)["details"] == {"limit": "entries", "max": 2, "actual": 3}


@pytest.mark.parametrize(("files", "paths"), [(2001, 2001), (2001, 1), (1, 2001)])
def test_folder_with_thousands_of_parts_is_413_archive_limit(api: Api, files: int, paths: int) -> None:
    """A-26 4: 파트 수가 몇 개든 상한(max_zip_entries)을 넘으면 프로젝트 오류 형식의 413 ARCHIVE_LIMIT다. 폼 파서는 상한+1번째
    파트에서 멈추므로 actual은 상한 + 1이다(그 뒤 파트는 읽지 않는다). 폼 파서 기본 한도(1000)에 걸려 400이 되면 안 된다."""
    limit = api.services.settings.upload.max_zip_entries
    assert max(files, paths) > limit
    res = api.client.post(BATCHES, files=[("files", (f"s{i}.md", b"x", "text/markdown")) for i in range(files)],
                          data={"paths": [f"d/s{i}.md" for i in range(paths)]})
    assert res.status_code == 413, res.text[:200]
    assert error(res)["code"] == "ARCHIVE_LIMIT"
    assert error(res)["details"] == {"limit": "entries", "max": limit, "actual": limit + 1}
    assert written(api) == NOTHING


# ---------------------------------------------------------------- A-26 오류(아무것도 쓰지 않는다)


def test_archive_and_files_together_or_neither_is_422(api: Api) -> None:
    data = make_zip([("a.md", b"x")])
    both = api.client.post(BATCHES, files=[("archive", ("a.zip", data)), ("files", ("a.md", b"x"))],
                           data={"paths": ["a.md"]})
    neither = api.client.post(BATCHES, data={"supplier": "SupplierA"})
    with_paths = api.client.post(BATCHES, files=[("archive", ("a.zip", data))], data={"paths": ["a.md"]})
    for res in (both, neither, with_paths):
        assert res.status_code == 422 and error(res)["details"]["reason"] == "archive_or_files", res.text
    assert written(api) == NOTHING


def test_archive_type_and_magic_are_415(api: Api) -> None:
    assert error(post_archive(api, make_zip([("a.md", b"x")]), name="a.rar"))["code"] == "UNSUPPORTED_FILE_TYPE"
    res = post_archive(api, b"plain text, not a zip", name="a.zip")
    assert res.status_code == 415 and error(res)["code"] == "UNSUPPORTED_FILE_TYPE"
    assert written(api) == NOTHING


def test_archive_size_is_413_and_long_name_is_422(api: Api) -> None:
    api = batch_limits(api, max_archive_bytes=100)
    res = post_archive(api, make_zip([("a.md", b"x" * 400)]) + b"\x00" * 200)
    assert res.status_code == 413 and error(res)["code"] == "FILE_TOO_LARGE"
    assert error(res)["details"] == {"max_bytes": 100}
    long = post_archive(api, make_zip([("a.md", b"x")]), name="n" * 300 + ".zip")
    assert long.status_code == 422 and error(long)["code"] == "FILENAME_TOO_LONG"
    assert written(api) == NOTHING


def test_eocd_entry_limit_is_413_without_opening_zipfile(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    api = batch_limits(api, max_zip_entries=2, max_members=2)
    data = make_zip([(f"{i}.md", b"x") for i in range(3)])
    opened: list[object] = []
    real = zipfile.ZipFile
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a, **k: opened.append(a) or real(*a, **k))
    res = post_archive(api, data)
    assert res.status_code == 413 and error(res)["details"] == {"limit": "entries", "max": 2, "actual": 3}
    assert opened == [] and written(api) == NOTHING


def test_broken_archive_and_false_declared_size_are_422(api: Api) -> None:
    broken = post_archive(api, b"PK\x03\x04" + b"\x01" * 100)
    assert broken.status_code == 422 and error(broken)["code"] == "ARCHIVE_INVALID"
    data = make_zip([("a.md", b"0123456789" * 10)])
    at = data.index(b"PK\x01\x02")
    lying = data[:at + 24] + struct.pack("<I", 5) + data[at + 28:]  # 중앙 디렉터리의 해제 크기를 작게
    res = post_archive(api, lying)
    assert res.status_code == 422 and error(res)["details"] == {"reason": "BadZipFile"}
    assert written(api) == NOTHING


def test_member_count_and_unpacked_sum_are_413(api: Api) -> None:
    few = batch_limits(api, max_members=2)
    res = post_archive(few, make_zip([("a.md", b"a"), ("b.md", b"b"), ("c.md", b"c"), ("x.docx", b"p")]))
    assert res.status_code == 413 and error(res)["details"] == {"limit": "members", "max": 2, "actual": 3}
    small = batch_limits(api, max_unpacked_bytes=15)
    res = post_archive(small, make_zip([("a.md", b"a" * 8), ("b.md", b"b" * 8)]))
    assert res.status_code == 413 and error(res)["details"] == {"limit": "unpacked_bytes", "max": 15, "actual": 16}
    assert written(api) == NOTHING


def test_reading_past_the_remaining_budget_is_413(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """선언 크기를 믿지 않는다: 계획이 통과해도 실제로 읽은 합이 상한을 넘으면 그 자리에서 413(H25)."""
    real = batches.plan_entries

    def understated(entries: list[Entry], upload: Any) -> Any:
        return real([replace(e, declared_size=1) for e in entries], upload)

    monkeypatch.setattr(batches, "plan_entries", understated)
    small = batch_limits(api, max_unpacked_bytes=15)
    res = post_folder(small, [("f/a.md", b"a" * 8), ("f/b.md", b"b" * 8)])
    assert res.status_code == 413 and error(res)["details"] == {"limit": "unpacked_bytes", "max": 15, "actual": 16}
    assert written(api) == NOTHING


def test_nothing_to_register_is_422_with_the_skips(api: Api) -> None:
    res = post_archive(api, make_zip([(".DS_Store", b"x"), ("a.pdf", b"p")]))
    assert res.status_code == 422 and error(res)["code"] == "ARCHIVE_EMPTY"
    assert error(res)["details"] == {"skipped": [{"path": ".DS_Store", "reason": "system_file"},
                                                 {"path": "a.pdf", "reason": "unsupported_type"}]}
    assert error(post_archive(api, make_zip([])))["code"] == "ARCHIVE_EMPTY"
    assert "csv" in error(post_archive(api, make_zip([])))["message"]
    assert written(api) == NOTHING


def test_unknown_supplier_is_checked_before_reading_a_large_archive(api: Api) -> None:
    api = batch_limits(api, max_archive_bytes=100)
    res = post_archive(api, b"PK\x03\x04" + b"\x00" * 500, supplier="NOPE")
    assert res.status_code == 422 and error(res)["code"] == "UNKNOWN_SUPPLIER"
    assert written(api) == NOTHING


def test_full_gate_is_429_and_writes_nothing(api: Api) -> None:
    gate = api.services.batch_gate
    held = [gate.try_enter() for _ in range(gate.max_concurrent)]  # 자리를 미리 잡는다(스레드 타이밍에 기대지 않는다)
    res = post_archive(api, make_zip([("a.md", b"x")]))
    assert res.status_code == 429 and error(res)["code"] == "UPLOAD_BUSY"
    assert error(res)["details"] == {"max_concurrent": gate.max_concurrent}
    assert written(api) == NOTHING
    held[0]()
    assert post_archive(api, make_zip([("a.md", b"x")])).status_code == 201  # 놓으면 다시 받는다


def test_gate_is_released_after_errors(api: Api) -> None:
    for _ in range(api.services.batch_gate.max_concurrent + 1):
        assert post_archive(api, b"not a zip").status_code == 415
    assert post_archive(api, make_zip([("a.md", b"x")])).status_code == 201


def test_request_body_over_the_route_limit_is_413(api: Api) -> None:
    conf = api.services.settings
    routes = tuple(r.model_copy(update={"max_bytes": 300}) if r.path == BATCHES else r
                   for r in conf.api.body_limit.routes)
    body = conf.api.body_limit.model_copy(update={"routes": routes})
    api = with_settings(api, conf.model_copy(update={"api": conf.api.model_copy(update={"body_limit": body})}))
    res = post_archive(api, make_zip([("a.md", bytes(range(256)) * 4)]))
    assert res.status_code == 413 and error(res)["code"] == "REQUEST_TOO_LARGE"
    assert written(api) == NOTHING


def test_failure_in_phase_two_keeps_registered_documents(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """2단계 도중 서버 오류(H32): 등록한 문서는 남고 묶음은 registering(reconcile 10e)."""
    real = batches.service.register_upload
    calls: list[str] = []

    def flaky(*args: Any, **kwargs: Any) -> tuple[str, str]:
        calls.append(kwargs["relative_path"])
        if len(calls) == 2:
            raise RuntimeError("디스크 오류")
        return real(*args, **kwargs)

    monkeypatch.setattr(batches.service, "register_upload", flaky)
    client = TestClient(create_app(api.services), raise_server_exceptions=False)
    res = client.post(BATCHES, files=[("archive", ("a.zip", make_zip([("a.md", b"A"), ("b.md", b"B")])))])
    assert res.status_code == 500
    [stuck] = api.ops.list_upload_batches(status="registering")
    assert [t["doc_id"] for t in api.ops.tasks_of_batch(stuck["batch_id"])] and calls == ["a.md", "b.md"]
    assert api.ops.list_documents(status=None, page=1, size=10)[1] == 1


# ---------------------------------------------------------------- A-27·A-28


def test_a27_returns_the_batch_and_404s(api: Api) -> None:
    created = post_archive(api, make_zip([("b.md", b"B"), ("A.md", b"A"), ("x.pdf", b"p")])).json()
    got = api.client.get(f"{BATCHES}/{created['batch_id']}")
    assert got.status_code == 200 and got.json() == created
    missing = api.client.get(f"{BATCHES}/01NOPE")
    assert missing.status_code == 404 and error(missing)["code"] == "BATCH_NOT_FOUND"


def test_a28_downloads_the_stored_archive(api: Api) -> None:
    data = make_zip([("a.md", b"A")])
    created = post_archive(api, data, name="협력사 꾸러미.zip").json()
    res = api.client.get(f"{BATCHES}/{created['batch_id']}/source")
    assert res.status_code == 200 and res.content == data
    assert res.headers["content-type"] == "application/zip"
    assert res.headers["content-disposition"].startswith("attachment; ")
    assert "filename*=UTF-8''" in res.headers["content-disposition"]
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["etag"] == f'"{hashlib.sha256(data).hexdigest()}"'
    assert res.headers["content-length"] == str(len(data))
    gate = api.services.download_gate
    held = [gate.try_enter() for _ in range(gate.max_concurrent)]
    assert len(held) == gate.max_concurrent  # 전송이 끝나면 자리가 돌아와 있어야 모두 잡힌다(새면 GateBusy)
    for release in held:
        release()


def test_a28_errors(api: Api) -> None:
    folder = post_folder(api, [("f/a.md", b"A")]).json()
    res = api.client.get(f"{BATCHES}/{folder['batch_id']}/source")
    assert res.status_code == 404 and error(res)["code"] == "SOURCE_NOT_STORED"
    assert error(api.client.get(f"{BATCHES}/01NOPE/source"))["code"] == "BATCH_NOT_FOUND"
    sources = api.services.ctx.sources
    assert sources is not None
    changed = post_archive(api, make_zip([("a.md", b"A")])).json()
    path = sources.local_path(archive_key(changed["batch_id"]))
    path.write_bytes(path.read_bytes() + b"tampered")
    res = api.client.get(f"{BATCHES}/{changed['batch_id']}/source")
    assert res.status_code == 409 and error(res)["code"] == "SOURCE_MISMATCH"
    path.unlink()
    res = api.client.get(f"{BATCHES}/{changed['batch_id']}/source")
    assert res.status_code == 404 and error(res)["code"] == "SOURCE_MISSING"
    gate = api.services.download_gate
    held = [gate.try_enter() for _ in range(gate.max_concurrent)]  # 앞의 오류 경로들이 자리를 놓았다
    res = api.client.get(f"{BATCHES}/{changed['batch_id']}/source")
    assert res.status_code == 429 and error(res)["details"] == {"max_concurrent": gate.max_concurrent}
    for release in held:
        release()


def test_openapi_lists_batch_routes() -> None:
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    assert "post" in paths[BATCHES]
    assert "get" in paths[f"{BATCHES}/{{batch_id}}"]
    assert "application/octet-stream" in paths[f"{BATCHES}/{{batch_id}}/source"]["get"]["responses"]["200"]["content"]


def test_specs_round_trip_through_an_archive(api: Api) -> None:
    names = sorted(p.name for p in SPECS.glob("spec_*"))
    res = post_archive(api, make_zip([(f"specs/{n}", (SPECS / n).read_bytes()) for n in names]))
    assert res.status_code == 201, res.text
    sources = api.services.ctx.sources
    assert sources is not None
    for doc in res.json()["documents"]:
        row = api.ops.get_source_doc(doc["doc_id"])
        assert row is not None and row["storage_key"] is not None
        assert sources.local_path(row["storage_key"]).read_bytes() == (SPECS / doc["filename"]).read_bytes()
    assert sorted(d["filename"] for d in res.json()["documents"]) == names
