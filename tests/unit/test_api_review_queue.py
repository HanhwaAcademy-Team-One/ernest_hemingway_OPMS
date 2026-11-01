"""A-21 검토 대기 목록과 읽기 쪽 필드(CR-004 U3: DocumentView.review_reasons·recheck, DraftView.resume_actions, A-05 값 길이).

여러 사양서를 한 운영 DB에 올려야 하므로 데모 백엔드 조립(GoldLibrary, 메모리 제품 저장소, 임시 SQLite)을 동기 실행기로 쓴다.
gold 사양서의 첫 검토 묶음(4.4절 group_of): 01·02 approvable, 03·08 blocked, 04·05 link_required, 06·07 class_pending.
07은 클래스가 정해지지 않았다(review_task.class_code null). 01은 블로킹 M10, 02~05·08은 M8(같은 Bolt 계열).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import load_settings
from registry.context import Backend, build_backend
from registry.contracts import DocumentPage, DocumentView, DraftView, ReviewQueuePage
from registry.lifecycle import RECHECK, resume_actions_for
from tests.api_util import Api
from tests.conftest import TEST_ENV
from tests.gold.conftest import load_gold

GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}
QUEUE = "/api/v1/review-queue"
GROUP_OF = {"spec_01_hexbolt_clean": "approvable", "spec_02_hexbolt_variant": "approvable",
            "spec_03_bom_sts": "blocked", "spec_04_flange_inch": "link_required",
            "spec_05_supplier_known": "link_required", "spec_06_bolt_generic": "class_pending",
            "spec_07_not_a_part": "class_pending", "spec_08_rule_violations": "blocked"}
M8 = ("spec_03_bom_sts", "spec_04_flange_inch", "spec_05_supplier_known", "spec_08_rule_violations")


@pytest.fixture
def demo() -> Iterator[tuple[Api, Backend]]:
    settings = load_settings(environ=GOLD_ENV, dotenv_path=None)
    backend = build_backend(settings)
    runner = Runner(backend.ctx, backend.open_graph, max_queue=20, sync=True, proposals=backend.proposals)
    svc = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                      ontology_versions=backend.ontology_versions,
                      download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                      batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent))
    yield Api(client=TestClient(create_app(svc)), services=svc), backend
    runner.close()
    backend.close()


@pytest.fixture
def api(demo: tuple[Api, Backend]) -> Api:
    return demo[0]


def start(api: Api, stem: str) -> dict[str, Any]:
    gold = load_gold(stem)
    return api.start(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})


def start_all(api: Api, stems: tuple[str, ...] | None = None) -> dict[str, dict[str, Any]]:
    return {stem: start(api, stem) for stem in (stems or tuple(GROUP_OF))}


def queue(api: Api, **params: Any) -> ReviewQueuePage:
    res = api.client.get(QUEUE, params=params)
    assert res.status_code == 200, res.text
    return ReviewQueuePage.model_validate(res.json())


def ids(page: ReviewQueuePage) -> list[str]:
    return [d.review_id for d in page.items]


def approve(api: Api, draft: dict[str, Any], **extra: Any) -> dict[str, Any]:
    res = api.post(draft["review_id"], "approve", reviewer="kim", review_round=draft["review_round"], **extra)
    assert res.status_code == 202, res.text
    api.run()
    return api.action(res.json()["action_id"])


# ---------------------------------------------------------------- A-21 탭·묶음·필터·쪽


def test_openapi_lists_review_queue_route() -> None:
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    assert "get" in paths["/api/v1/review-queue"]


def test_default_is_all_tab_oldest_first_with_counts(api: Api) -> None:
    drafts = start_all(api)
    page = queue(api)
    assert (page.page, page.size, page.total) == (1, 50, 8)
    assert ids(page) == [d["review_id"] for d in drafts.values()]  # 업로드 순(oldest)
    assert [d.review_reasons.group for d in page.items if d.review_reasons] == list(GROUP_OF.values())
    counts = page.counts.model_dump()
    assert counts == {"total": 8, "approvable_total": 4, "needs_action_total": 4, "class_pending": 2, "blocked": 2,
                      "pending_edits": 0, "link_required": 2, "approvable": 2, "unsummarized": 0, "recheck": 0}
    newest = queue(api, order="newest")
    assert ids(newest) == list(reversed(ids(page)))


def test_tabs_and_groups_filter_rows_but_not_counts(api: Api) -> None:
    drafts = start_all(api)
    by_group = {g: [drafts[s]["review_id"] for s, gg in GROUP_OF.items() if gg == g] for g in set(GROUP_OF.values())}
    everything = queue(api).counts
    approvable = queue(api, tab="approvable")
    assert sorted(ids(approvable)) == sorted(by_group["approvable"] + by_group["link_required"])
    assert approvable.total == 4 and approvable.counts == everything  # counts는 탭·묶음 필터 전 값
    needs = queue(api, tab="needs_action")
    assert sorted(ids(needs)) == sorted(by_group["class_pending"] + by_group["blocked"])
    assert all(d.review_reasons and not d.review_reasons.approvable for d in needs.items)
    blocked = queue(api, tab="needs_action", group="blocked")
    assert sorted(ids(blocked)) == sorted(by_group["blocked"]) and blocked.counts == everything
    link = queue(api, group="link_required")  # tab all 안의 묶음
    assert sorted(ids(link)) == sorted(by_group["link_required"])


def test_class_filter_includes_descendants_and_excludes_unclassified(api: Api) -> None:
    drafts = start_all(api)
    unclassified = drafts["spec_07_not_a_part"]["review_id"]
    assert api.ops.get_review_task(unclassified)["class_code"] is None  # type: ignore[index]
    assert unclassified in ids(queue(api))  # class를 주지 않으면 나온다
    bolt = queue(api, **{"class": "Bolt"})  # 상위 클래스 → 하위 전부
    assert bolt.total == 7 and unclassified not in ids(bolt)
    assert bolt.counts.total == 7 and bolt.counts.class_pending == 1  # counts에도 클래스 필터가 적용된다
    flange = queue(api, **{"class": "HexFlangeBolt"})
    assert ids(flange) == [drafts["spec_04_flange_inch"]["review_id"]]
    unknown = queue(api, **{"class": "NoSuchClass"})
    assert (unknown.total, unknown.items, unknown.counts.total) == (0, [], 0)


def test_supplier_filter_and_paging(api: Api) -> None:
    drafts = start_all(api)
    supplier_a = queue(api, supplier="SupplierA")
    expected = [d["review_id"] for d in drafts.values() if d["document"]["supplier"] == "SupplierA"]
    assert ids(supplier_a) == expected and supplier_a.counts.total == len(expected)
    pages = [queue(api, size=3, page=n) for n in (1, 2, 3)]
    assert [p.total for p in pages] == [8, 8, 8] and [len(p.items) for p in pages] == [3, 3, 2]
    assert sum((ids(p) for p in pages), []) == ids(queue(api))
    assert queue(api, size=3, page=4).items == []


@pytest.mark.parametrize("params", [
    {"tab": "approvable", "group": "blocked"},  # tab 밖의 group
    {"tab": "needs_action", "group": "approvable"},
    {"foo": "1"},  # 모르는 매개변수
    {"size": 201}, {"size": 0}, {"page": 0},
    {"tab": "done"}, {"group": "rejected"}, {"order": "random"},
    {"class": "C" * 65}, {"supplier": "S" * 65},
])
def test_bad_query_is_422(api: Api, params: dict[str, Any]) -> None:
    res = api.client.get(QUEUE, params=params)
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_REQUEST", res.text


def test_pending_edits_move_row_to_pending_edits_group(api: Api) -> None:
    drafts = start_all(api, ("spec_01_hexbolt_clean", "spec_06_bolt_generic"))
    rid = drafts["spec_01_hexbolt_clean"]["review_id"]
    res = api.client.patch(f"/api/v1/drafts/{rid}", json={"reviewer": "kim", "review_round": 1,
                                                          "edits": {"length": "45", "material": "SUS316"}})
    assert res.status_code == 200, res.text
    page = queue(api)
    reasons = next(d.review_reasons for d in page.items if d.review_id == rid)
    assert reasons is not None
    assert (reasons.group, reasons.approvable, reasons.pending_edit_count) == ("pending_edits", False, 2)
    assert (page.counts.pending_edits, page.counts.approvable, page.counts.needs_action_total) == (1, 0, 2)
    assert ids(queue(api, tab="needs_action", group="pending_edits")) == [rid]
    assert queue(api, tab="approvable").items == []


def test_unsummarized_rows_only_in_all_tab(api: Api) -> None:
    """queue_group이 비어 있는 건(migrate review-queue 전)은 '전체' 탭에서 묶음을 고르지 않았을 때만 나온다(D12)."""
    drafts = start_all(api, ("spec_01_hexbolt_clean", "spec_03_bom_sts"))
    rid = drafts["spec_01_hexbolt_clean"]["review_id"]
    api.ops.update_review_task(rid, queue_group=None)
    page = queue(api)
    assert rid in ids(page) and page.counts.unsummarized == 1 and page.counts.total == 2
    assert page.counts.approvable_total + page.counts.needs_action_total == 1
    assert rid not in ids(queue(api, tab="approvable")) and rid not in ids(queue(api, group="approvable"))
    row = next(d for d in page.items if d.review_id == rid)
    assert row.review_reasons is not None and row.review_reasons.group == "approvable"  # 사유는 payload로 계산한다


# ---------------------------------------------------------------- 재확인 표시(D1·D9)


def test_recheck_hint_after_new_part_in_same_scope(api: Api) -> None:
    drafts = start_all(api)
    registered = approve(api, drafts["spec_02_hexbolt_variant"])["result"]
    assert registered["review_status"] == "registered"
    part_no = registered["part_no"]
    page = queue(api)
    hinted = {d.review_id: d.recheck for d in page.items if d.recheck is not None}
    assert set(hinted) == {drafts[s]["review_id"] for s in M8}  # 같은 계열·같은 블로킹 키(M10·분류 없음은 아니다)
    assert all(h.part_nos == [part_no] and h.total == 1 for h in hinted.values())
    assert page.counts.recheck == 4 and page.counts.total == 7  # 등록된 건은 빠진다

    target = drafts["spec_03_bom_sts"]
    status = api.client.get(f"/api/v1/documents/{target['document']['doc_id']}/status").json()
    assert status["recheck"] == {"part_nos": [part_no], "total": 1}  # A-03도 같은 값
    assert api.draft(target["review_id"])["document"]["recheck"] == {"part_nos": [part_no], "total": 1}  # A-04

    res = api.post(target["review_id"], RECHECK, reviewer="kim", review_round=target["review_round"])
    assert res.status_code == 202, res.text
    api.run()
    after = queue(api)
    assert after.counts.recheck == 3
    assert next(d for d in after.items if d.review_id == target["review_id"]).recheck is None  # 재확인 뒤 사라진다


def test_recheck_hint_caps_part_nos_but_counts_total(demo: tuple[Api, Backend]) -> None:
    api, backend = demo
    cap = backend.ctx.settings.review_queue.recheck_part_nos_max  # type: ignore[union-attr]
    draft = start(api, "spec_03_bom_sts")
    task = api.ops.get_review_task(draft["review_id"])
    assert task is not None and task["dedupe_family"] == "Bolt"
    for n in range(cap + 2):  # 다른 검토 건이 같은 범위로 신규 등록한 사건을 직접 쓴다
        api.ops.record_registration(f"OTHER{n:02d}", f"P-9{n:010d}", {}, [], new_part={
            "class_code": "HexBolt", "family_root": "Bolt", "blocking_key": task["dedupe_blocking_key"],
            "ontology_version": "x"})
    row = queue(api).items[0]
    assert row.recheck is not None and row.recheck.total == cap + 2
    assert row.recheck.part_nos == [f"P-9{n:010d}" for n in range(cap)]


# ---------------------------------------------------------------- DocumentView.review_reasons(D10)


def test_review_reasons_same_on_a03_a11_a21(api: Api) -> None:
    drafts = start_all(api, ("spec_03_bom_sts", "spec_04_flange_inch"))
    listed = DocumentPage.model_validate(api.client.get("/api/v1/documents").json())
    queued = queue(api)
    for draft in drafts.values():
        status = DocumentView.model_validate(
            api.client.get(f"/api/v1/documents/{draft['document']['doc_id']}/status").json())
        a11 = next(d for d in listed.items if d.review_id == draft["review_id"])
        a21 = next(d for d in queued.items if d.review_id == draft["review_id"])
        a04 = DraftView.model_validate(api.draft(draft["review_id"])).document
        assert status.review_reasons is not None
        assert status.review_reasons == a11.review_reasons == a21.review_reasons == a04.review_reasons
    blocked = queued.items[0].review_reasons
    assert blocked is not None and blocked.group == "blocked" and blocked.blocker_count == 2
    assert [r.code for r in blocked.reasons][:2] == ["unresolved_concept", "missing_required"]  # 승인 차단 먼저
    link = queued.items[1].review_reasons
    assert link is not None and (link.group, link.approvable) == ("link_required", True)
    assert link.top_duplicate is not None and link.top_duplicate.verdict == "confirmed"


def test_review_reasons_null_when_not_in_review_or_no_payload(api: Api) -> None:
    draft = start(api, "spec_01_hexbolt_clean")
    approve(api, draft)
    doc_id = draft["document"]["doc_id"]
    done = api.client.get(f"/api/v1/documents/{doc_id}/status").json()
    assert done["status"] == "registered" and done["review_reasons"] is None and done["recheck"] is None
    assert queue(api).items == []

    uploaded = api.upload("spec_03_bom_sts.txt").json()  # 처리 전(payload 없음)
    assert uploaded["review_reasons"] is None
    api.ops.update_review_task(uploaded["review_id"], status="in_review")  # in_review인데 payload가 없는 건
    status = api.client.get(f"/api/v1/documents/{uploaded['doc_id']}/status").json()
    assert status["status"] == "in_review" and status["review_reasons"] is None and status["recheck"] is None


# ---------------------------------------------------------------- DraftView.resume_actions(D7)


def test_resume_actions_follow_lifecycle_and_match_a19_precheck(api: Api) -> None:
    drafts = start_all(api, ("spec_01_hexbolt_clean", "spec_06_bolt_generic"))
    extracted, generic = drafts["spec_01_hexbolt_clean"], drafts["spec_06_bolt_generic"]
    assert extracted["resume_actions"] == ["approve", "edit", "set_class", "reject", "recheck"]
    assert extracted["allowed_actions"] == ["approve", "edit", "set_class", "reject"]  # payload 값은 그대로(gold)
    assert generic["resume_actions"] == ["set_class", "reject"]
    assert generic["resume_actions"] == resume_actions_for(generic["allowed_actions"])
    refused = api.post(generic["review_id"], RECHECK, reviewer="kim", review_round=1)  # 같은 표본에서 A-19도 거절
    assert refused.status_code == 409 and refused.json()["error"]["details"]["reason"] == "not_extracted"

    api.ops.update_review_task(extracted["review_id"], status="failed", failed_reason="테스트")
    assert api.draft(extracted["review_id"])["resume_actions"] == []  # in_review가 아니면 빈 목록


# ---------------------------------------------------------------- A-05 값 길이(D25)


def test_save_edits_value_length_limit(demo: tuple[Api, Backend]) -> None:
    api, backend = demo
    limit = backend.ctx.settings.normalize.max_value_length  # type: ignore[union-attr]
    draft = start(api, "spec_01_hexbolt_clean")
    path = f"/api/v1/drafts/{draft['review_id']}"
    body = {"reviewer": "kim", "review_round": 1}
    raw = "가" * (limit + 1)
    res = api.client.patch(path, json={**body, "edits": {"material": raw, "length": "45"}})
    assert res.status_code == 422, res.text
    error = res.json()["error"]
    assert error["code"] == "INVALID_REQUEST"
    assert error["details"] == {"prop_keys": ["material"], "max_length": limit}
    assert raw not in res.text  # 값 원문을 싣지 않는다
    assert api.ops.list_draft_edits(draft["review_id"]) == {}  # 일부만 저장하지 않는다
    assert api.client.patch(path, json={**body, "edits": {"material": "가" * limit}}).status_code == 200
    assert api.client.patch(path, json={**body, "edits": {"length": 10.0 ** 80}}).status_code == 200  # 숫자는 검사 밖
