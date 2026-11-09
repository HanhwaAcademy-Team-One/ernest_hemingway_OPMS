"""A-24 원본 내려받기·A-25 텍스트 원문 보기(CR-006 H14~H19, H45). 동기 실행기 + 임시 SQLite + tmp_path 보관소(tests/api_util.py)."""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from registry.api import sources as api_sources
from registry.api.sources import GatedStream, block_locations
from registry.config import PROJECT_ROOT
from registry.contracts import SourceTextView
from registry.ids import new_ulid
from registry.llm.gold_llm import GoldLLM
from registry.ops_commands import MIGRATE_SOURCES, RECONCILE_REPORT, RECONCILE_VERIFY_SOURCES
from registry.parsing.base import build_parsers
from registry.parsing.text import decode_text, split_blocks, split_spans
from registry.sources.local import LocalSourceStore
from tests.api_util import SPECS, Api, ApiFactory, api_factory

GOLD = PROJECT_ROOT / "data" / "gold"
SOURCE = "/api/v1/documents/{}/source"
TEXT = "/api/v1/documents/{}/source/text"


def gold(stem: str) -> GoldLLM:
    return GoldLLM.from_file(GOLD / f"{stem}.llm.json")


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def code(res: Any) -> str:
    return str(res.json()["error"]["code"])


def store_of(api: Api) -> LocalSourceStore:
    store = api.services.ctx.sources
    assert isinstance(store, LocalSourceStore)
    return store


def uploaded(api: Api, name: str, **kwargs: Any) -> dict[str, Any]:
    res = api.upload(name, **kwargs)
    assert res.status_code == 201, res.text
    return dict(res.json())


def key_of(api: Api, doc_id: str) -> str:
    doc = api.ops.get_source_doc(doc_id)
    assert doc is not None and doc["storage_key"]
    return doc["storage_key"]


def gate_is_free(api: Api) -> bool:
    """자리를 모두 잡아 볼 수 있으면 아무도 쥐고 있지 않다(잡은 자리는 다시 놓는다)."""
    gate = api.services.download_gate
    held = []
    try:
        for _ in range(gate.max_concurrent):
            held.append(gate.try_enter())
        return True
    except Exception:
        return False
    finally:
        for release in held:
            release()


# ---------------------------------------------------------------- A-24 내려받기


def test_a24_returns_the_original_bytes_with_safe_headers(make: ApiFactory) -> None:
    api = make()
    data = (SPECS / "spec_01_hexbolt_clean.md").read_bytes()
    doc = uploaded(api, "spec_01_hexbolt_clean.md", as_name="사양서 v2.md")
    res = api.client.get(SOURCE.format(doc["doc_id"]))
    assert res.status_code == 200 and res.content == data
    headers = res.headers
    assert headers["content-type"] == "text/markdown"  # 허용 목록, charset 없음
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert headers["cache-control"] == "no-store"
    assert headers["etag"] == f'"{hashlib.sha256(data).hexdigest()}"'
    assert headers["content-length"] == str(len(data))
    disposition = headers["content-disposition"]
    assert disposition.startswith("attachment; ")  # 항상 attachment
    assert "filename*=UTF-8''" + quote("사양서 v2.md", safe="!#$&+-.^_`|~") in disposition
    assert 'filename="___ v2.md"' in disposition
    assert gate_is_free(api)


def test_a24_xlsx_content_type(make: ApiFactory) -> None:
    api = make()
    doc = uploaded(api, "spec_02_hexbolt_variant.xlsx")
    res = api.client.get(SOURCE.format(doc["doc_id"]))
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert res.content == (SPECS / "spec_02_hexbolt_variant.xlsx").read_bytes()


def test_a24_not_found_not_stored_and_missing(make: ApiFactory) -> None:
    api = make()
    assert code(api.client.get(SOURCE.format("NOPE"))) == "DOCUMENT_NOT_FOUND"
    legacy = new_ulid()  # 보관하지 않은 문서(평가·이전 전)
    api.ops.add_source_doc(doc_id=legacy, doc_no=api.ops.next_display_no("doc"), filename="old.md", path="old.md",
                           sha256="0" * 64, size_bytes=1, supplier=None)
    res = api.client.get(SOURCE.format(legacy))
    assert res.status_code == 404 and code(res) == "SOURCE_NOT_STORED"
    assert res.json()["error"]["details"] == {"doc_id": legacy, "command": MIGRATE_SOURCES}
    doc = uploaded(api, "spec_03_bom_sts.txt")
    store_of(api).local_path(key_of(api, doc["doc_id"])).unlink()
    res = api.client.get(SOURCE.format(doc["doc_id"]))
    assert res.status_code == 404 and code(res) == "SOURCE_MISSING"
    assert res.json()["error"]["details"] == {"doc_id": doc["doc_id"], "command": RECONCILE_REPORT}
    assert gate_is_free(api)  # 앞쪽 종료 경로에서도 자리를 놓는다


@pytest.mark.parametrize("tamper", [b"x", None], ids=["size", "same-size"])
def test_a24_hash_mismatch_is_409(make: ApiFactory, tamper: bytes | None) -> None:
    api = make()
    doc = uploaded(api, "spec_03_bom_sts.txt")
    path = store_of(api).local_path(key_of(api, doc["doc_id"]))
    original = path.read_bytes()
    path.write_bytes(original + tamper if tamper else bytes([original[0] ^ 1]) + original[1:])
    res = api.client.get(SOURCE.format(doc["doc_id"]))
    assert res.status_code == 409 and code(res) == "SOURCE_MISMATCH"
    assert res.json()["error"]["details"] == {"doc_id": doc["doc_id"], "command": RECONCILE_VERIFY_SOURCES}
    assert gate_is_free(api)


def test_a24_and_a25_are_429_when_the_gate_is_full(make: ApiFactory) -> None:
    api = make()
    doc = uploaded(api, "spec_03_bom_sts.txt")
    gate = api.services.download_gate
    held = [gate.try_enter() for _ in range(gate.max_concurrent)]  # 미리 채운다(스레드 타이밍에 기대지 않는다)
    for url in (SOURCE, TEXT):
        res = api.client.get(url.format(doc["doc_id"]))
        assert res.status_code == 429 and code(res) == "DOWNLOAD_BUSY"
        assert res.json()["error"]["details"] == {"max_concurrent": gate.max_concurrent}
    held.pop()()
    assert api.client.get(SOURCE.format(doc["doc_id"])).status_code == 200
    for release in held:
        release()
    assert gate_is_free(api)


def test_a24_is_declared_in_openapi(make: ApiFactory) -> None:
    paths = make().client.get("/openapi.json").json()["paths"]
    assert "application/octet-stream" in paths["/api/v1/documents/{doc_id}/source"]["get"]["responses"]["200"]["content"]
    assert "get" in paths["/api/v1/documents/{doc_id}/source/text"]


# ---------------------------------------------------------------- 게이트 놓기(StreamingResponse 끊김·취소, 후속)


class Releases:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> None:
        self.count += 1


def _scope() -> dict[str, Any]:
    return {"type": "http", "asgi": {"spec_version": "2.4", "version": "3.0"}, "method": "GET", "path": "/x",
            "headers": []}


async def _never_disconnect() -> dict[str, Any]:
    await asyncio.sleep(3600)
    return {"type": "http.disconnect"}


def _streamed(send: Any) -> tuple[Releases, io.BytesIO, BaseException | None]:
    releases, stream = Releases(), io.BytesIO(b"x" * 300_000)
    response = GatedStream(stream, releases, {"Content-Length": "300000"})
    try:
        asyncio.run(response(_scope(), _never_disconnect, send))
    except BaseException as exc:  # noqa: BLE001 - 끊김 종류와 상관없이 놓이는지 본다
        return releases, stream, exc
    return releases, stream, None


def test_gated_stream_releases_after_a_normal_response() -> None:
    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    releases, stream, error = _streamed(send)
    assert error is None and releases.count == 1 and stream.closed
    assert b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body") == b"x" * 300_000


def test_gated_stream_releases_when_the_client_disconnects_before_the_body() -> None:
    async def send(message: dict[str, Any]) -> None:
        raise OSError("연결 끊김")  # http.response.start부터 실패: 생성기는 시작되지 않는다

    releases, stream, error = _streamed(send)
    assert error is not None and releases.count == 1 and stream.closed


def test_gated_stream_releases_when_the_client_disconnects_mid_body() -> None:
    bodies = 0

    async def send(message: dict[str, Any]) -> None:
        nonlocal bodies
        if message["type"] == "http.response.body":
            bodies += 1
            if bodies == 2:
                raise OSError("연결 끊김")

    releases, stream, error = _streamed(send)
    assert error is not None and releases.count == 1 and stream.closed


def test_gated_stream_releases_when_the_task_is_cancelled() -> None:
    releases, stream = Releases(), io.BytesIO(b"x" * 300_000)
    response = GatedStream(stream, releases, {"Content-Length": "300000"})

    async def main() -> None:
        started = asyncio.Event()

        async def send(message: dict[str, Any]) -> None:
            started.set()
            await asyncio.sleep(3600)  # 느린 클라이언트

        task = asyncio.create_task(response(_scope(), _never_disconnect, send))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert releases.count == 1 and stream.closed


# ---------------------------------------------------------------- A-25 원문 보기


def _text_view(api: Api, doc_id: str) -> SourceTextView:
    res = api.client.get(TEXT.format(doc_id))
    assert res.status_code == 200, res.text
    return SourceTextView.model_validate(res.json())


def test_a25_lines_and_locations_match_the_review_payload(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    doc = uploaded(api, "spec_03_bom_sts.txt")
    before = _text_view(api, doc["doc_id"])
    assert before.locations == {} and before.encoding == "utf-8-sig"  # payload 전(uploaded)
    assert api.process(doc["doc_id"]).status_code == 202
    api.run()
    view = _text_view(api, doc["doc_id"])
    text, _ = decode_text((SPECS / "spec_03_bom_sts.txt").read_bytes())
    assert view.lines == text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    payload = api.ops.current_payload(doc["review_id"])
    assert payload is not None
    spans = split_spans(text)
    assert set(view.locations) == {b["block_id"] for b in payload["blocks"]} and view.locations
    for i, span in enumerate(spans, start=1):
        found = view.locations[f"b{i}"]
        assert (found.line_start, found.line_end) == (span[2], span[3])
    assert view.filename == "spec_03_bom_sts.txt" and gate_is_free(api)


def test_a25_cp949_text(make: ApiFactory) -> None:
    api = make()
    data = "품명: 육각볼트\r\n\r\n재질: SUS304".encode("cp949")
    doc = uploaded(api, "spec_03_bom_sts.txt", data=data, as_name="bom.txt")
    view = _text_view(api, doc["doc_id"])
    assert view.encoding == "cp949" and view.lines == ["품명: 육각볼트", "", "재질: SUS304"]


def test_a25_old_contract_version_payload_still_works(make: ApiFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """H19: payload의 contract_version을 보지 않는다(blocks의 block_id·kind·text만 읽는다)."""
    api = make()
    doc = uploaded(api, "spec_03_bom_sts.txt")
    text, _ = decode_text((SPECS / "spec_03_bom_sts.txt").read_bytes())
    blocks = [{"block_id": f"b{i}", "kind": k, "text": t} for i, (k, t) in enumerate(split_blocks(text), start=1)]
    monkeypatch.setattr(api.ops, "current_payloads",
                        lambda review_ids: {r: {"contract_version": "1", "blocks": blocks} for r in review_ids})
    assert set(_text_view(api, doc["doc_id"]).locations) == {b["block_id"] for b in blocks}


def test_a25_spans_disagreeing_with_the_parser_give_no_locations(make: ApiFactory,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    api = make()
    doc = uploaded(api, "spec_03_bom_sts.txt")
    text, _ = decode_text((SPECS / "spec_03_bom_sts.txt").read_bytes())
    blocks = [{"block_id": f"b{i}", "kind": k, "text": t} for i, (k, t) in enumerate(split_blocks(text), start=1)]
    monkeypatch.setattr(api.ops, "current_payloads", lambda ids: {r: {"blocks": blocks} for r in ids})
    monkeypatch.setattr(api_sources, "split_spans", lambda t: [("text", "다른 분할", 1, 1)])
    view = _text_view(api, doc["doc_id"])
    assert view.locations == {} and view.lines  # 틀린 줄을 가리키지 않고 비운다


def test_a24_a25_csv_is_a_text_source_with_record_start_end_lines(make: ApiFactory, tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """csv: A-24는 text/csv, A-25는 block_id r{시작 줄}에 시작~끝 줄을 준다(따옴표 안 줄바꿈이 있는 레코드는 여러 줄)."""
    api = make()
    data = '품명,규격,비고\n"육각볼트",M10,"첫 줄\n둘째 줄"\n\n너트,M8,x\n'.encode()
    doc = uploaded(api, "quote.csv", data=data)
    res = api.client.get(SOURCE.format(doc["doc_id"]))
    assert res.status_code == 200 and res.content == data and res.headers["content-type"] == "text/csv"
    assert _text_view(api, doc["doc_id"]).locations == {}  # payload 전
    settings = api.services.settings
    source = tmp_path / "quote.csv"
    source.write_bytes(data)
    blocks = [dict(b) for b in build_parsers(settings.upload, settings.split).parse(source)]
    monkeypatch.setattr(api.ops, "current_payloads", lambda ids: {r: {"blocks": blocks} for r in ids})
    view = _text_view(api, doc["doc_id"])
    assert view.lines == ["품명,규격,비고", '"육각볼트",M10,"첫 줄', '둘째 줄"', "", "너트,M8,x", ""]
    assert {k: (v.line_start, v.line_end) for k, v in view.locations.items()} == {"r2": (2, 3), "r5": (5, 5)}
    blocks[1]["text"] = "바뀐 블록"  # 파서 블록과 다르면 그 블록에는 범위를 주지 않는다
    assert set(_text_view(api, doc["doc_id"]).locations) == {"r2"}
    assert gate_is_free(api)


def test_a25_xlsx_and_undecodable_text_are_415(make: ApiFactory) -> None:
    api = make()
    sheet = uploaded(api, "spec_02_hexbolt_variant.xlsx")
    res = api.client.get(TEXT.format(sheet["doc_id"]))
    assert res.status_code == 415 and code(res) == "SOURCE_NOT_TEXT"
    assert res.json()["error"]["details"] == {"doc_id": sheet["doc_id"], "source_kind": "spreadsheet"}
    broken = uploaded(api, "spec_03_bom_sts.txt", data=b"\xff\xfe\xfa\xff", as_name="broken.txt")
    res = api.client.get(TEXT.format(broken["doc_id"]))
    assert res.status_code == 415 and res.json()["error"]["details"] == {"doc_id": broken["doc_id"],
                                                                          "reason": "encoding"}
    assert gate_is_free(api)


def test_a25_errors_shared_with_a24(make: ApiFactory) -> None:
    api = make()
    assert code(api.client.get(TEXT.format("NOPE"))) == "DOCUMENT_NOT_FOUND"
    doc = uploaded(api, "spec_03_bom_sts.txt")
    path = store_of(api).local_path(key_of(api, doc["doc_id"]))
    path.write_bytes(bytes([path.read_bytes()[0] ^ 1]) + path.read_bytes()[1:])
    assert code(api.client.get(TEXT.format(doc["doc_id"]))) == "SOURCE_MISMATCH"
    path.unlink()
    assert code(api.client.get(TEXT.format(doc["doc_id"]))) == "SOURCE_MISSING"
    assert gate_is_free(api)


def test_a25_reads_at_most_max_bytes_plus_one(make: ApiFactory) -> None:
    api = make()
    limit = api.services.settings.upload.max_bytes
    doc = uploaded(api, "spec_03_bom_sts.txt")
    path = store_of(api).local_path(key_of(api, doc["doc_id"]))
    path.write_bytes(b"a" * (limit + 10))  # 기록은 상한 안인데 파일이 상한을 넘는다 → 바뀐 원본
    assert code(api.client.get(TEXT.format(doc["doc_id"]))) == "SOURCE_MISMATCH"
    big = new_ulid()  # 기록부터 상한 밖인 옛 원본(이전한 CLI 문서 등)
    stored = store_of(api).put(f"{big}.txt", b"b" * (limit + 1))
    api.ops.add_source_doc(doc_id=big, doc_no=api.ops.next_display_no("doc"), filename="big.txt", path="big.txt",
                           sha256=stored.sha256, size_bytes=stored.size_bytes, supplier=None, storage_key=stored.key)
    res = api.client.get(TEXT.format(big))
    assert res.status_code == 415 and res.json()["error"]["details"]["reason"] == "too_large"
    assert api.client.get(SOURCE.format(big)).status_code == 200  # 내려받기는 된다


def test_block_locations_skip_changed_blocks() -> None:
    text = "품명: 볼트\n\n설명 첫 줄\n설명 둘째 줄\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    spans = split_spans(text)
    blocks = [{"block_id": "b1", "kind": "kv", "text": "품명: 볼트"},
              {"block_id": "b2", "kind": "text", "text": "바뀐 텍스트"},  # 텍스트가 다르면 뺀다
              {"block_id": "b3", "kind": "kv", "text": "a=1 | b=2"},  # 종류가 다르면 뺀다
              {"block_id": "b9", "kind": "kv", "text": "없는 블록"},
              {"block_id": "시트!A1", "kind": "kv", "text": "엑셀"}]
    found = block_locations(spans, text, blocks)
    assert {k: (v.line_start, v.line_end) for k, v in found.items()} == {"b1": (1, 1)}
    blocks[1]["text"], blocks[2]["kind"] = "설명 첫 줄\n설명 둘째 줄", "table_row"
    found = block_locations(spans, text, blocks)
    assert {k: (v.line_start, v.line_end) for k, v in found.items()} == {"b1": (1, 1), "b2": (3, 4), "b3": (8, 8)}
