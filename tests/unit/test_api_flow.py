"""웹 API 흐름(PRD Step 10 할 일 7). TestClient + GoldLLM + InMemoryProductRepo + 임시 SQLite·InMemorySaver + 동기 실행기.

작업은 api.run()을 부를 때만 돈다. 그래서 '넣은 뒤 실행 전' 같은 순서를 테스트가 정한다(sleep 없음).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from registry.config import PROJECT_ROOT
from registry.contracts import CONTRACT_VERSION, ActionView, DocumentView, DraftView
from registry.llm.gold_llm import GoldLLM
from registry.ops_commands import MIGRATE_REVIEW_PAYLOADS
from registry.payload_migration import migrate_review_payloads
from registry import service
from registry.service import sha256_of
from registry.stores.ops_repo import SourceDocRow
from tests.api_util import SPECS, Api, ApiFactory, api_factory

GOLD = PROJECT_ROOT / "data" / "gold"
NEW_SPEC03 = {"material": "SUS304", "strengthGrade": "A2-70"}


def gold(stem: str) -> GoldLLM:
    return GoldLLM.from_file(GOLD / f"{stem}.llm.json")


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def code(res: Any) -> str:
    return res.json()["error"]["code"]


def round_of(draft: dict[str, Any]) -> dict[str, Any]:
    return {"reviewer": "kim", "review_round": draft["review_round"]}


def test_spec03_save_apply_link_approve(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    doc = api.upload("spec_03_bom_sts.txt")
    assert doc.status_code == 201 and doc.json()["status"] == "uploaded"
    doc_id, review_id = doc.json()["doc_id"], doc.json()["review_id"]
    queued = api.process(doc_id)
    assert queued.status_code == 202 and queued.json()["status"] == "processing"
    waiting = DocumentView.model_validate(api.client.get(f"/api/v1/documents/{doc_id}/status").json())
    assert waiting.status == "processing" and waiting.current_stage is None  # 대기열에서 차례를 기다린다
    assert [s.state for s in waiting.stages] == ["done"] + ["waiting"] * 7
    api.run()
    status = DocumentView.model_validate(api.client.get(f"/api/v1/documents/{doc_id}/status").json())
    assert status.status == "in_review" and status.current_stage == "review" and status.review_round == 1
    assert [s.state for s in status.stages] == ["done"] * 6 + ["running", "waiting"]

    draft = api.draft(review_id)
    assert draft["review_round"] == 1 and draft["approve_blockers"] == ["unresolved_concept:material",
                                                                        "missing_required:strengthGrade"]
    events = len(api.ops.list_evidence_events(review_id))
    saved = api.client.patch(f"/api/v1/drafts/{review_id}", json={**round_of(draft), "edits": NEW_SPEC03})
    assert saved.status_code == 200
    assert saved.json()["pending_edits"] == NEW_SPEC03 and saved.json()["review_round"] == 1  # 저장은 라운드를 만들지 않는다
    assert len(api.ops.list_evidence_events(review_id)) == events  # evidence_event도 없다

    blocked = api.post(review_id, "approve", **round_of(draft))
    assert blocked.status_code == 409 and code(blocked) == "PENDING_EDITS"

    apply = api.post(review_id, "apply", **round_of(draft))
    assert apply.status_code == 202 and apply.json()["status"] == "queued"
    assert api.draft(review_id)["pending_edits"] == {}  # 저장분은 작업에 담기고 지워졌다
    api.run()
    applied = ActionView.model_validate(api.action(apply.json()["action_id"]))
    assert applied.status == "done" and applied.result is not None
    assert (applied.result.review_status, applied.result.review_round, applied.result.returned_issues) == ("in_review", 2, [])
    assert [a["action"] for a in api.ops.list_review_actions(review_id)] == ["edit"]

    draft = api.draft(review_id)
    assert draft["review_round"] == 2 and draft["approve_blockers"] == []
    assert (draft["duplicates"][0]["part_no"], draft["duplicates"][0]["verdict"]) == ("P-00000000001", "confirmed")

    before = len(api.client.get("/api/v1/parts/P-00000000001").json()["documents"])
    approve = api.post(review_id, "approve", **round_of(draft), link_to="P-00000000001")
    assert approve.status_code == 202
    api.run()
    done = ActionView.model_validate(api.action(approve.json()["action_id"]))
    assert done.status == "done" and done.result is not None
    assert (done.result.review_status, done.result.part_no) == ("registered", "P-00000000001")
    part = api.client.get("/api/v1/parts/P-00000000001").json()
    assert len(part["documents"]) == before + 1 and part["documents"][-1]["review_id"] == review_id
    final = DocumentView.model_validate(api.client.get(f"/api/v1/documents/{doc_id}/status").json())
    assert final.status == "registered" and final.part_no == "P-00000000001" and final.last_action is not None
    assert all(s.state == "done" for s in final.stages)


def test_confirmed_without_link_returns_to_review(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    review_id = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{review_id}", json={**round_of(draft), "edits": NEW_SPEC03})
    api.post(review_id, "apply", **round_of(draft))
    api.run()
    draft = api.draft(review_id)
    res = api.post(review_id, "approve", **round_of(draft))
    assert res.status_code == 202
    doc_id = draft["document"]["doc_id"]
    assert api.client.get(f"/api/v1/documents/{doc_id}/status").json()["status"] == "processing"
    api.run()
    done = ActionView.model_validate(api.action(res.json()["action_id"]))
    assert done.result is not None and done.result.review_status == "in_review"
    assert [i.code for i in done.result.returned_issues] == ["duplicate_unresolved"]
    assert api.client.get(f"/api/v1/documents/{doc_id}/status").json()["status"] == "in_review"
    assert api.draft(review_id)["review_round"] == 3


def test_reject_and_set_class_keep_drafts_in_review_action(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"material": "SUS316"}})
    res = api.post(rid, "reject", **round_of(draft), reject_reason="LOW_QUALITY")
    assert res.status_code == 202
    api.run()
    assert api.action(res.json()["action_id"])["result"]["review_status"] == "rejected"
    assert api.draft(rid)["pending_edits"] == {}
    assert api.ops.list_review_actions(rid)[0]["payload"]["discarded_edits"] == {"material": "SUS316"}

    api6 = make(gold("spec_06_bolt_generic"))
    draft = api6.start("spec_06_bolt_generic.md")
    rid = draft["review_id"]
    assert draft["allowed_actions"] == ["set_class", "reject"] and draft["properties"] == []
    unknown = api6.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"material": "SUS304"}})
    assert unknown.status_code == 422 and code(unknown) == "UNKNOWN_PROPERTY"  # 이 화면에 없는 속성
    api6.ops.save_draft_edits(rid, 1, {"note": "x"}, "kim")  # 화면 밖에서 남은 저장분도 클래스 지정이 버리고 남긴다
    res = api6.post(rid, "class", **round_of(draft), class_code="HexBolt")
    api6.run()
    done = api6.action(res.json()["action_id"])
    assert done["result"]["review_status"] == "in_review" and done["result"]["review_round"] == 2
    assert api6.ops.list_review_actions(rid)[0]["payload"]["discarded_edits"] == {"note": "x"}
    assert api6.draft(rid)["allowed_actions"] == ["approve", "edit", "set_class", "reject"]


def test_double_approve_is_one_action_and_stale_round_is_409(make: ApiFactory) -> None:
    api = make(gold("spec_01_hexbolt_clean"))
    draft = api.start("spec_01_hexbolt_clean.md")
    rid = draft["review_id"]
    first = api.post(rid, "approve", **round_of(draft))
    second = api.post(rid, "approve", **round_of(draft))
    assert (first.status_code, second.status_code) == (202, 200)
    assert second.json() == first.json()
    other = api.post(rid, "reject", **round_of(draft), reject_reason="OTHER")
    assert other.status_code == 409 and code(other) == "ACTION_EXISTS"
    api.run()
    assert len(api.ops.list_review_actions(rid)) == 1
    assert api.action(first.json()["action_id"])["result"]["review_status"] == "registered"
    again = api.post(rid, "approve", **round_of(draft))  # 끝난 뒤 다시 눌러도 같은 작업
    assert again.status_code == 200 and again.json()["status"] == "done"


def test_stale_round_after_round_moved(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": NEW_SPEC03})
    api.post(rid, "apply", **round_of(draft))
    api.run()  # 그 사이 라운드 2가 됐다
    res = api.post(rid, "approve", **round_of(draft), link_to="P-00000000001")  # 라운드 1 화면에서 승인
    assert res.status_code == 409 and code(res) == "STALE_ROUND"
    assert res.json()["error"]["details"] == {"review_round": 1, "current_round": 2}
    stale_save = api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"material": "SUS316"}})
    assert stale_save.status_code == 409 and code(stale_save) == "STALE_ROUND"


def test_patch_after_apply_is_not_mixed_into_apply(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": NEW_SPEC03})
    apply = api.post(rid, "apply", **round_of(draft))
    late = api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": {"pitch": "1.0"}})  # 실행 전
    assert late.status_code == 200 and late.json()["pending_edits"] == {"pitch": "1.0"}
    api.run()
    request = api.ops.get_action(apply.json()["action_id"])
    assert request is not None and request["request"]["edits"] == NEW_SPEC03
    after = DraftView.model_validate(api.draft(rid))
    assert after.review_round == 2 and after.pending_edits == {"pitch": "1.0"} and after.pending_edits_stale
    pitch = next(p for p in after.properties if p.prop_key == "pitch")
    assert pitch.value == 1.25  # 반영되지 않았다(M8 피치 생략의 관례값 그대로, KAN-104)


def test_draft_reads_previous_round_while_job_runs(make: ApiFactory) -> None:
    seen: list[tuple[str, int]] = []
    holder: dict[str, Api] = {}

    def during(review_id: str, stage: str) -> None:
        if "api" in holder and holder["api"].ops.current_payload(review_id) is not None:
            res = holder["api"].client.get(f"/api/v1/drafts/{review_id}")
            assert res.status_code == 200
            seen.append((stage, res.json()["review_round"]))

    api = make(gold("spec_03_bom_sts"), on_stage=during)
    holder["api"] = api
    draft = api.start("spec_03_bom_sts.txt")
    rid = draft["review_id"]
    api.client.patch(f"/api/v1/drafts/{rid}", json={**round_of(draft), "edits": NEW_SPEC03})
    api.post(rid, "apply", **round_of(draft))
    api.run()
    assert seen and {r for _, r in seen} == {1}  # 실행 중 조회는 이전 라운드를 그대로 보인다
    assert {s for s, _ in seen} >= {"review", "validate", "dedupe"}
    assert api.draft(rid)["review_round"] == 2


def test_upload_checks(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    sneaky = api.upload("spec_03_bom_sts.txt", as_name="../../etc/spec.txt")
    assert sneaky.status_code == 201 and sneaky.json()["filename"] == "spec.txt"
    stored = api.ops.get_source_doc(sneaky.json()["doc_id"])
    sources = api.services.ctx.sources
    assert stored is not None and sources is not None
    assert stored["storage_key"] == f"{sneaky.json()['doc_id']}.txt"  # 키는 서버가 만든다(CR-006 H2)
    assert Path(stored["path"]) == sources.local_path(stored["storage_key"])
    assert Path(stored["path"]).read_bytes() == (SPECS / "spec_03_bom_sts.txt").read_bytes()
    assert stored["sha256"] == sha256_of(SPECS / "spec_03_bom_sts.txt")
    assert sneaky.json()["source_kind"] == "text" and sneaky.json()["batch"] is None

    big = api.upload("x.txt", data=b"a" * (api.services.settings.upload.max_bytes + 1))
    assert big.status_code == 413 and code(big) == "FILE_TOO_LARGE"
    fake = api.upload("spec_03_bom_sts.txt", as_name="sheet.xlsx")  # 확장자만 바꾼 파일
    assert fake.status_code == 415 and code(fake) == "UNSUPPORTED_FILE_TYPE"
    assert code(api.upload("spec.pdf", data=b"%PDF")) == "UNSUPPORTED_FILE_TYPE"
    unknown = api.upload("spec_03_bom_sts.txt", supplier="NoSuchCo")
    assert unknown.status_code == 422 and code(unknown) == "UNKNOWN_SUPPLIER"
    real_xlsx = api.upload("spec_02_hexbolt_variant.xlsx", supplier="SupplierB", supplier_part_no="X-1")
    assert real_xlsx.status_code == 201 and real_xlsx.json()["supplier_part_no"] == "X-1"
    assert real_xlsx.json()["source_kind"] == "spreadsheet"
    archive = api.upload("bundle.zip", data=bytes.fromhex("504b0506") + bytes(18))
    assert archive.status_code == 415 and code(archive) == "UNSUPPORTED_FILE_TYPE"
    assert "묶음 업로드" in archive.json()["error"]["message"]
    limit = api.services.settings.upload.max_name_chars
    long_name = api.upload("x.txt", as_name="a" * (limit - 3) + ".txt", data=b"Item: bolt")  # 256자
    assert long_name.status_code == 422 and code(long_name) == "FILENAME_TOO_LONG"
    assert long_name.json()["error"]["details"] == {"max_chars": limit}
    assert api.upload("x.txt", as_name="a" * (limit - 4) + ".txt", data=b"Item: bolt").status_code == 201  # 255자
    body_limit = api.services.settings.api.body_limit.routes[0].max_bytes
    huge = api.client.post("/api/v1/documents", files={"file": ("h.txt", b"a" * (body_limit + 1))})
    assert huge.status_code == 413 and code(huge) == "REQUEST_TOO_LARGE"

    again = api.upload("spec_03_bom_sts.txt")
    assert again.status_code == 201
    assert again.json()["duplicate_of"]["doc_id"] == sneaky.json()["doc_id"]  # 업로드는 막지 않는다


def test_process_reads_the_stored_original_not_the_row_path(make: ApiFactory) -> None:
    """A-02의 그래프 입력은 storage_key의 local_path다(H12). 행의 path가 다른 곳을 가리켜도 보관본으로 처리한다."""
    api = make(gold("spec_03_bom_sts"))
    doc = api.upload("spec_03_bom_sts.txt").json()
    with api.ops.write_session() as s:
        row = s.get(SourceDocRow, doc["doc_id"])
        assert row is not None
        row.path = str(Path("no") / "such" / "file.txt")
    assert api.process(doc["doc_id"]).status_code == 202
    api.run()
    status = api.client.get(f"/api/v1/documents/{doc['doc_id']}/status").json()
    assert status["status"] == "in_review", status["failed_reason"]


def test_queue_full_is_429(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"), max_queue=1)
    a = api.upload("spec_03_bom_sts.txt").json()
    b = api.upload("spec_03_bom_sts.txt").json()
    assert api.process(a["doc_id"]).status_code == 202
    full = api.process(b["doc_id"])
    assert full.status_code == 429 and code(full) == "QUEUE_FULL"
    assert api.client.get(f"/api/v1/documents/{b['doc_id']}/status").json()["status"] == "uploaded"
    again = api.process(a["doc_id"])
    assert again.status_code == 409 and code(again) == "INVALID_STATE"  # 이미 처리 중


def test_failure_records_stage_then_process_resumes_from_failed_node(make: ApiFactory) -> None:
    calls = {"n": 0}

    def flaky_dedupe(state: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("일부러 실패")
        return {"duplicates": [], "issues_by_stage": {"dedupe": []}}

    api = make(gold("spec_03_bom_sts"), node_overrides={"dedupe": flaky_dedupe})
    doc = api.upload("spec_03_bom_sts.txt").json()
    api.process(doc["doc_id"])
    api.run()
    failed = DocumentView.model_validate(api.client.get(f"/api/v1/documents/{doc['doc_id']}/status").json())
    assert failed.status == "failed" and failed.current_stage == "dedupe" and "일부러 실패" in (failed.failed_reason or "")
    assert [s.state for s in failed.stages][4:6] == ["done", "failed"]
    assert api.process(doc["doc_id"]).status_code == 202
    api.run()
    assert api.client.get(f"/api/v1/documents/{doc['doc_id']}/status").json()["status"] == "in_review"
    assert calls["n"] == 2  # 실패한 노드부터(parse·extract는 다시 돌지 않는다)


def test_document_list(make: ApiFactory) -> None:
    api = make(gold("spec_03_bom_sts"))
    api.start("spec_03_bom_sts.txt")
    api.upload("spec_03_bom_sts.txt")
    page = api.client.get("/api/v1/documents", params={"status": "in_review"}).json()
    assert page["total"] == 1 and page["items"][0]["status"] == "in_review"
    assert api.client.get("/api/v1/documents").json()["total"] == 2


def test_outdated_payload_is_409_and_current_is_200(make: ApiFactory) -> None:
    """저장된 payload가 옛 계약 버전("1")이면 A-04·A-05가 409 PAYLOAD_OUTDATED다. 읽을 때 몰래 바꾸지 않고,
    A-05는 저장하기 전에 멈춘다. 현재 버전이면 200이다."""
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    review_id = draft["review_id"]
    assert draft["contract_version"] == CONTRACT_VERSION  # 지금 버전으로 저장된 payload는 200
    stored = api.ops.current_payload(review_id)
    assert stored is not None
    api.ops.record_payload(review_id, stored["review_round"], {**stored, "contract_version": "1"})

    res = api.client.get(f"/api/v1/drafts/{review_id}")
    assert res.status_code == 409 and code(res) == "PAYLOAD_OUTDATED"
    assert res.json()["error"]["details"] == {
        "review_id": review_id, "stored_version": "1", "current_version": CONTRACT_VERSION,
        "command": MIGRATE_REVIEW_PAYLOADS}
    assert MIGRATE_REVIEW_PAYLOADS == "registry migrate review-payloads --apply"  # 운영 명령 형식은 `registry …`
    saved = api.client.patch(f"/api/v1/drafts/{review_id}", json={**round_of(draft), "edits": NEW_SPEC03})
    assert saved.status_code == 409 and code(saved) == "PAYLOAD_OUTDATED"
    assert api.ops.list_draft_edits(review_id) == {}  # 쓰기 전에 멈춤


def test_migrate_review_payloads_clears_payload_outdated(make: ApiFactory) -> None:
    """409 PAYLOAD_OUTDATED가 안내한 명령(migrate review-payloads --apply)을 돌리면 같은 초안이 200이 된다."""
    api = make(gold("spec_03_bom_sts"))
    draft = api.start("spec_03_bom_sts.txt")
    review_id = draft["review_id"]
    stored = api.ops.current_payload(review_id)
    assert stored is not None
    api.ops.record_payload(review_id, stored["review_round"], {**stored, "contract_version": "1"})
    assert api.client.get(f"/api/v1/drafts/{review_id}").status_code == 409
    assert migrate_review_payloads(api.ops, apply=False).changes == 1  # dry run은 쓰지 않는다
    assert api.client.get(f"/api/v1/drafts/{review_id}").status_code == 409
    assert migrate_review_payloads(api.ops, apply=True).changes == 1
    res = api.client.get(f"/api/v1/drafts/{review_id}")
    assert res.status_code == 200 and res.json() == draft
    assert migrate_review_payloads(api.ops, apply=True).changes == 0  # 멱등


def test_document_views_always_carry_source_kind_batch_and_relative_path(make: ApiFactory) -> None:
    """CR-006: DocumentView의 새 필드 셋은 응답에 항상 채워진다(보관 안 함·묶음 아님은 null). A-03·A-11이 같은 값을 준다."""
    api = make(gold("spec_03_bom_sts"))
    text = api.upload("spec_03_bom_sts.txt").json()
    sheet = api.upload("spec_02_hexbolt_variant.xlsx").json()
    ctx = api.services.ctx
    _, unstored = service.register_document(ctx, SPECS / "spec_03_bom_sts.txt", status="uploaded")  # start_run 경로(보관 안 함)
    ops = api.ops
    ops.add_upload_batch(batch_id="01JBATCH000000000000000000", kind="archive", filename="pack.zip",
                         storage_key=None, sha256=None, size_bytes=None, supplier=None)
    _, in_batch = service.register_upload(ctx, b"Item: Hex bolt", ext="md", filename="a.md", supplier=None,
                                          supplier_part_no=None, status="uploaded",
                                          batch_id="01JBATCH000000000000000000", relative_path="pack/a.md")
    expected = {
        text["doc_id"]: ("text", None, None), sheet["doc_id"]: ("spreadsheet", None, None),
        unstored: (None, None, None),
        in_batch: ("text", {"batch_id": "01JBATCH000000000000000000", "kind": "archive", "filename": "pack.zip"},
                   "pack/a.md"),
    }
    listed = api.client.get("/api/v1/documents").json()["items"]
    assert {d["doc_id"]: (d["source_kind"], d["batch"], d["relative_path"]) for d in listed} == expected
    for doc_id, fields in expected.items():
        status = api.client.get(f"/api/v1/documents/{doc_id}/status").json()
        assert (status["source_kind"], status["batch"], status["relative_path"]) == fields
        assert {"source_kind", "batch", "relative_path"} <= set(status)
