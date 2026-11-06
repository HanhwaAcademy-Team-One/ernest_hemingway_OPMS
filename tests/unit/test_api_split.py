"""다중 후보(CR-012 U3) 웹 API: A-01 csv, A-02 문서 단위, A-03 candidates, A-04 candidate, A-09 연결 문서, A-11 필터·정렬,
A-21 candidate, A-25 합집합, A-27 후보 번호 순, A-33 검토 번호, A-36 분할안 조회, A-37 분할 확인.
동기 실행기 TestClient(tests/api_util)로 실제 라우트를 부른다. 분할안은 운영 DB에만 있고 체크포인터는 읽지 않는다."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import Response

from registry.config import PROJECT_ROOT
from registry.contracts import ApiError, DocumentView, ReviewQueuePage, SourceTextView, SplitProposalView
from registry.llm.gold_llm import GoldLLM
from registry.proposals.records import ProposalDeps
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory
from tests.api_util import settings as api_settings
from tests.proposal_util import nut_draft, stage_proposal
from tests.unit.test_api_batches import BATCHES, make_zip, post_archive

DOCS = "/api/v1/documents"
TABLE = "spec_09_mixed_table.csv"  # 후보 5개(r4~r8), 공통 r1 r2 r9
SECTIONS = "spec_10_mixed_sections.md"  # 후보 2개(육각볼트·육각플랜지볼트)
GOLD = PROJECT_ROOT / "data" / "gold"
# 속성 겹침이 없는 제목 섹션 둘: 부품 하나의 사양서일 수 있어 single + ambiguous이고, 규칙이 물러난 안(alternative)이 남는다
AMBIGUOUS = """# 육각볼트 M10 사양서

## 볼트 치수

나사 규격: M10
길이: 45 mm

## 볼트 재질 및 표면처리

재질: SUS304
표면처리: 아연도금
""".encode()


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def error(res: Response) -> dict[str, Any]:
    assert res.status_code >= 400, res.text
    return ApiError.model_validate(res.json()).error.model_dump()


def proposed(api: Api, name: str = TABLE, *, data: bytes | None = None) -> dict[str, Any]:
    """업로드 → 처리 → 실행: 후보 1이 uploaded로 돌아오고 분할안만 기록된다(형제 없음). 업로드 응답을 돌려준다."""
    res = api.upload(name, data=data)
    assert res.status_code == 201, res.text
    doc = res.json()
    assert api.process(doc["doc_id"]).status_code == 202
    assert api.run() == 1
    return dict(doc)


def confirm(api: Api, doc_id: str, **body: Any) -> Response:
    return api.client.post(f"{DOCS}/{doc_id}/split", json={"action": "split", "reviewer": "kim", **body})


def confirmed(api: Api, name: str = TABLE, **body: Any) -> dict[str, Any]:
    doc = proposed(api, name)
    res = confirm(api, doc["doc_id"], **body)
    assert res.status_code == 200, res.text
    return doc


def view(res: Response) -> DocumentView:
    assert res.status_code in (200, 201, 202), res.text
    return DocumentView.model_validate(res.json())


def status_of(api: Api, doc_id: str) -> DocumentView:
    return view(api.client.get(f"{DOCS}/{doc_id}/status"))


def split_of(api: Api, doc_id: str) -> SplitProposalView:
    res = api.client.get(f"{DOCS}/{doc_id}/split")
    assert res.status_code == 200, res.text
    return SplitProposalView.model_validate(res.json())


# ---------------------------------------------------------------- A-01


def test_a01_csv_upload_is_201_and_has_no_candidate_yet(api: Api) -> None:
    res = api.upload(TABLE)
    assert res.status_code == 201
    doc = view(res)
    assert (doc.status, doc.source_kind, doc.filename) == ("uploaded", "text", TABLE)
    assert (doc.candidate, doc.candidates, doc.plan_state) == (None, [], None)  # 계획 전


# ---------------------------------------------------------------- A-02·A-11 확인 대기


def test_a02_waiting_for_split_confirmation_is_409_and_queues_nothing(api: Api) -> None:
    doc = proposed(api)
    waiting = status_of(api, doc["doc_id"])
    assert (waiting.status, waiting.plan_state, waiting.candidate, waiting.candidates) == ("uploaded", "proposed", None, [])
    res = api.process(doc["doc_id"])
    body = error(res)
    assert res.status_code == 409 and body["code"] == "SPLIT_CONFIRM_REQUIRED"
    assert body["details"] == {"doc_id": doc["doc_id"]}
    assert api.services.runner.pending == 0 and api.run() == 0  # 작업을 넣지 않았다
    assert api.ops.get_review_task(doc["review_id"])["status"] == "uploaded"  # type: ignore[index]


def test_a11_plan_state_filter_lists_only_documents_waiting_for_confirmation(api: Api) -> None:
    doc = proposed(api)
    plain = api.upload("spec_03_bom_sts.txt").json()
    listed = api.client.get(DOCS, params={"plan_state": "proposed"}).json()
    assert listed["total"] == 1 and [d["review_id"] for d in listed["items"]] == [doc["review_id"]]
    assert listed["items"][0]["plan_state"] == "proposed"
    everything = api.client.get(DOCS).json()
    assert {d["review_id"] for d in everything["items"]} == {doc["review_id"], plain["review_id"]}
    assert api.client.get(DOCS, params={"plan_state": "nope"}).status_code == 422


# ---------------------------------------------------------------- A-36


def test_a36_shows_the_stored_proposal_with_server_made_allowed_and_reasons(api: Api) -> None:
    doc = proposed(api)
    got = split_of(api, doc["doc_id"])
    assert (got.doc_id, got.filename, got.plan_state, got.recommended) == (doc["doc_id"], TABLE, "proposed", "table_rows")
    assert got.allowed == ["split_proposal", "no_split"] and got.alternative is None and got.decision is None
    assert [r.code for r in got.reasons] == ["multiple_candidates"] and got.reasons[0].message
    assert got.proposal is not None and got.proposal.method == "table_rows"
    assert [c.candidate_no for c in got.proposal.candidates] == [1, 2, 3, 4, 5]
    assert got.proposal.candidates[0].block_ids == ["r4"] and got.proposal.common_block_ids == ["r1", "r2", "r9"]
    texts = {b.block_id: b for b in got.blocks}
    assert set(texts) == {"r1", "r2", "r4", "r5", "r6", "r7", "r8", "r9"}
    assert texts["r4"].text.startswith("품명=육각볼트") and texts["r4"].kind == "table_row"


def test_a36_sections_proposal_and_ambiguous_single_with_alternative(api: Api) -> None:
    sections = split_of(api, proposed(api, SECTIONS)["doc_id"])
    assert sections.recommended == "sections" and sections.allowed == ["split_proposal", "no_split"]
    assert sections.proposal is not None and len(sections.proposal.candidates) == 2
    ambiguous = split_of(api, proposed(api, "ambiguous.md", data=AMBIGUOUS)["doc_id"])
    assert ambiguous.recommended == "single" and ambiguous.proposal is None
    assert ambiguous.alternative is not None and ambiguous.alternative.method == "sections"
    assert ambiguous.allowed == ["split_alternative", "no_split"]  # 규칙이 권한 안이 없어 split_proposal은 없다
    assert [r.code for r in ambiguous.reasons] == ["no_shared_property"]


def test_a36_is_404_for_documents_without_a_proposal(api: Api) -> None:
    plain = api.upload("spec_03_bom_sts.txt").json()  # 계획 전
    res = api.client.get(f"{DOCS}/{plain['doc_id']}/split")
    assert res.status_code == 404 and error(res)["code"] == "SPLIT_NOT_FOUND"
    assert error(api.client.get(f"{DOCS}/NOPE/split"))["code"] == "DOCUMENT_NOT_FOUND"


def test_a36_reads_only_the_ops_db(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """보관소의 원본 파일을 읽지 않는다. 라우트는 실행기(체크포인터)를 만지지 않는 읽기 경로다(API 요청 스레드 규칙)."""
    doc = proposed(api)
    sources = api.services.ctx.sources
    assert sources is not None

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("분할안 조회가 보관소를 읽었다")

    for name in ("open", "local_path"):
        monkeypatch.setattr(sources, name, forbidden)
    assert api.client.get(f"{DOCS}/{doc['doc_id']}/split").status_code == 200


# ---------------------------------------------------------------- A-37


def test_a37_split_creates_siblings_and_wakes_the_runner(api: Api) -> None:
    doc = proposed(api)
    woken: list[int] = []
    api.services.runner.subscribe(lambda: woken.append(1))
    res = confirm(api, doc["doc_id"])
    first = view(res)
    assert (first.review_id, first.status, first.plan_state) == (doc["review_id"], "uploaded", "confirmed")
    assert first.candidate is not None
    assert (first.candidate.candidate_no, first.candidate.candidate_count, first.candidate.split_method) == (1, 5, "table_rows")
    assert first.candidate.common_block_ids == ["r1", "r2", "r9"] and first.candidate.supplier_part_no_withheld
    assert woken == [1]  # 자동 시작이 형제를 바로 집어 가도록 깨운다
    tasks = api.ops.tasks_of_doc(doc["doc_id"])
    assert [t["candidate_no"] for t in tasks] == [1, 2, 3, 4, 5] and {t["status"] for t in tasks} == {"uploaded"}
    done = split_of(api, doc["doc_id"])
    assert done.plan_state == "confirmed" and done.allowed == []
    assert done.decision is not None
    assert (done.decision.action, done.decision.use, done.decision.exclude, done.decision.reviewer) == ("split", "proposal", [], "kim")
    stored = api.ops.get_source_doc(doc["doc_id"])
    assert stored is not None and done.decision.decided_at == stored["plan_decided_at"]


def test_a37_exclude_moves_the_block_to_the_common_blocks(api: Api) -> None:
    doc = proposed(api)
    first = view(confirm(api, doc["doc_id"], exclude=[5]))
    assert first.candidate is not None and first.candidate.candidate_count == 4
    assert first.candidate.common_block_ids == ["r1", "r2", "r8", "r9"]  # 뺀 후보 5(r8)의 블록은 공통이 된다
    assert split_of(api, doc["doc_id"]).decision.exclude == [5]  # type: ignore[union-attr]
    assert len(api.ops.tasks_of_doc(doc["doc_id"])) == 4


def test_a37_no_split_keeps_one_candidate(api: Api) -> None:
    doc = proposed(api)
    first = view(api.client.post(f"{DOCS}/{doc['doc_id']}/split", json={"action": "no_split", "reviewer": "kim"}))
    assert (first.candidate, first.candidates, first.plan_state) == (None, [], "confirmed")
    assert len(api.ops.tasks_of_doc(doc["doc_id"])) == 1
    assert split_of(api, doc["doc_id"]).decision.action == "no_split"  # type: ignore[union-attr]


def test_a37_alternative_can_be_chosen_when_the_rule_withdrew(api: Api) -> None:
    doc = proposed(api, "ambiguous.md", data=AMBIGUOUS)
    first = view(confirm(api, doc["doc_id"], use="alternative"))
    assert first.candidate is not None and first.candidate.split_method == "sections" and first.candidate.candidate_count == 2


@pytest.mark.parametrize(("body", "status", "code"), [
    ({"exclude": [2, 3, 4, 5]}, 422, "SPLIT_TOO_FEW"),
    ({"exclude": [99]}, 422, "INVALID_REQUEST"),
    ({"use": "alternative"}, 422, "INVALID_REQUEST"),
    ({"action": "no_split", "exclude": [2]}, 422, "INVALID_REQUEST"),
    ({"reviewer": ""}, 422, "INVALID_REQUEST"),
    ({"action": "later"}, 422, "INVALID_REQUEST"),
])
def test_a37_refusals_write_nothing(api: Api, body: dict[str, Any], status: int, code: str) -> None:
    doc = proposed(api)
    res = confirm(api, doc["doc_id"], **body)
    assert res.status_code == status and error(res)["code"] == code
    assert split_of(api, doc["doc_id"]).plan_state == "proposed"  # 아직 확인 대기
    assert len(api.ops.tasks_of_doc(doc["doc_id"])) == 1


def test_a37_second_confirmation_is_409_and_changes_nothing(api: Api) -> None:
    doc = confirmed(api)
    before = [t["review_id"] for t in api.ops.tasks_of_doc(doc["doc_id"])]
    res = confirm(api, doc["doc_id"], exclude=[5], reviewer="lee")
    assert res.status_code == 409 and error(res)["code"] == "SPLIT_NOT_PENDING"
    assert [t["review_id"] for t in api.ops.tasks_of_doc(doc["doc_id"])] == before
    assert split_of(api, doc["doc_id"]).decision.reviewer == "kim"  # type: ignore[union-attr]


def test_a37_is_409_while_candidate_one_is_processing(api: Api) -> None:
    doc = proposed(api)
    assert api.ops.transition_review_task(doc["review_id"], from_={"uploaded"}, to="processing")
    res = confirm(api, doc["doc_id"])
    assert res.status_code == 409 and error(res)["code"] == "SPLIT_NOT_PENDING"
    assert split_of(api, doc["doc_id"]).plan_state == "proposed" and len(api.ops.tasks_of_doc(doc["doc_id"])) == 1


def test_a37_not_pending_and_unknown_documents(api: Api) -> None:
    plain = api.upload("spec_03_bom_sts.txt").json()  # 분할안이 없다
    res = confirm(api, plain["doc_id"])
    assert res.status_code == 409 and error(res)["code"] == "SPLIT_NOT_PENDING"
    assert error(confirm(api, "NOPE"))["code"] == "DOCUMENT_NOT_FOUND"


def test_a37_goes_through_the_write_guards(api: Api) -> None:
    """기존 쓰기 요청과 같은 가드(Origin·Content-Type)와 본문 상한을 지난다."""
    doc = proposed(api)
    url = f"{DOCS}/{doc['doc_id']}/split"
    body = {"action": "split", "reviewer": "kim"}
    assert api.client.post(url, json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    assert api.client.post(url, content=json.dumps(body), headers={"Content-Type": "text/plain"}).status_code == 415
    limit = api.services.settings.api.body_limit.default_bytes
    huge = api.client.post(url, content=b" " * (limit + 1), headers={"Content-Type": "application/json"})
    assert huge.status_code == 413
    assert split_of(api, doc["doc_id"]).plan_state == "proposed"


# ---------------------------------------------------------------- A-02 문서 단위(확인 뒤)


def test_a02_queues_siblings_in_candidate_order_as_far_as_the_queue_allows(make: ApiFactory) -> None:
    api = make(max_queue=2)
    doc = confirmed(api)
    res = api.process(doc["doc_id"])
    assert res.status_code == 202 and view(res).review_id == doc["review_id"]  # 응답은 후보 1의 뷰
    assert [t["status"] for t in api.ops.tasks_of_doc(doc["doc_id"])] == [
        "processing", "processing", "uploaded", "uploaded", "uploaded"]  # 후보 번호 순으로 자리만큼
    full = api.process(doc["doc_id"])  # 이미 가득 찼고 하나도 못 넣었다
    assert full.status_code == 429 and error(full)["code"] == "QUEUE_FULL"
    assert [t["status"] for t in api.ops.tasks_of_doc(doc["doc_id"])][2:] == ["uploaded"] * 3


def test_a02_skips_candidates_that_are_not_processable_and_409s_when_none_is(api: Api) -> None:
    doc = confirmed(api)
    tasks = api.ops.tasks_of_doc(doc["doc_id"])
    assert api.ops.transition_review_task(tasks[1]["review_id"], from_={"uploaded"}, to="processing")
    assert api.process(doc["doc_id"]).status_code == 202
    assert [t["status"] for t in api.ops.tasks_of_doc(doc["doc_id"])] == ["processing"] * 5
    again = api.process(doc["doc_id"])  # 처리 가능한 후보가 없다
    assert again.status_code == 409 and error(again)["code"] == "INVALID_STATE"
    assert error(again)["details"] == {"status": "processing"}


# ---------------------------------------------------------------- A-03 candidates


def test_a03_lists_the_candidates_in_order(api: Api) -> None:
    doc = confirmed(api)
    got = status_of(api, doc["doc_id"])
    assert got.review_id == doc["review_id"] and got.candidate is not None
    assert [(c.candidate_no, c.status, c.part_no, c.class_code) for c in got.candidates] == [
        (n, "uploaded", None, None) for n in (1, 2, 3, 4, 5)]
    tasks = api.ops.tasks_of_doc(doc["doc_id"])
    assert [c.review_id for c in got.candidates] == [t["review_id"] for t in tasks]
    assert [c.review_no for c in got.candidates] == [t["review_no"] for t in tasks]
    assert got.candidates[0].label and got.candidates[0].current_stage == "upload"


def test_a03_documents_with_one_candidate_have_no_candidate_rows(api: Api) -> None:
    doc = api.upload("spec_03_bom_sts.txt").json()
    got = status_of(api, doc["doc_id"])
    assert (got.candidate, got.candidates) == (None, [])


# ---------------------------------------------------------------- A-04·A-11·A-21 후보 1이 처리돼 검토 대기가 된 뒤


def reviewing(make: ApiFactory) -> tuple[Api, dict[str, Any]]:
    """후보 1만 gold 응답으로 검토 대기까지 돌린다(대기열 자리 1개 → 후보 1만 들어간다)."""
    api = make(GoldLLM.from_file(GOLD / "spec_09_mixed_table.llm.json", candidate_no=1), max_queue=1)
    doc = confirmed(api)
    assert api.process(doc["doc_id"]).status_code == 202
    assert api.run() == 1
    assert api.ops.get_review_task(doc["review_id"])["status"] == "in_review"  # type: ignore[index]
    return api, doc


def test_a04_draft_document_carries_the_candidate(make: ApiFactory) -> None:
    api, doc = reviewing(make)
    candidate = api.draft(doc["review_id"])["document"]["candidate"]
    assert candidate["candidate_no"] == 1 and candidate["candidate_count"] == 5
    assert candidate["common_block_ids"] == ["r1", "r2", "r9"] and candidate["supplier_part_no_withheld"] is True


def test_a11_rows_are_per_review_in_candidate_order_with_candidate_and_plan_state(make: ApiFactory) -> None:
    api, doc = reviewing(make)
    items = api.client.get(DOCS).json()["items"]
    assert [i["candidate"]["candidate_no"] for i in items] == [1, 2, 3, 4, 5]  # 같은 문서 안은 후보 번호 순
    assert {i["plan_state"] for i in items} == {"confirmed"} and {i["candidates"].__len__() for i in items} == {0}
    assert items[0]["review_id"] == doc["review_id"] and items[0]["status"] == "in_review"
    assert [i["candidate"]["label"] for i in items] == [c["candidate_label"] for c in map(dict, api.ops.tasks_of_doc(doc["doc_id"]))]


def test_a11_candidate_is_read_per_page_not_per_row(make: ApiFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    api, doc = reviewing(make)
    calls = {"docs": 0}
    real = api.ops.source_docs_by_ids

    def counted(doc_ids: Any) -> Any:
        calls["docs"] += 1
        return real(doc_ids)

    monkeypatch.setattr(api.ops, "source_docs_by_ids", counted)
    monkeypatch.setattr(api.ops, "get_source_doc", lambda doc_id: pytest.fail("행마다 문서를 읽었다"))
    assert len(api.client.get(DOCS).json()["items"]) == 5
    assert calls["docs"] == 1


def test_a21_review_queue_rows_carry_the_candidate(make: ApiFactory) -> None:
    api, doc = reviewing(make)
    page = ReviewQueuePage.model_validate(api.client.get("/api/v1/review-queue").json())
    assert [i.review_id for i in page.items] == [doc["review_id"]]
    assert page.items[0].candidate is not None and page.items[0].candidate.candidate_count == 5


def test_documents_with_one_candidate_keep_candidate_null_after_processing(make: ApiFactory) -> None:
    api = make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"))
    draft = api.start("spec_03_bom_sts.txt")
    assert draft["document"]["candidate"] is None and draft["document"]["candidates"] == []
    assert api.client.get(DOCS).json()["items"][0]["candidate"] is None


# ---------------------------------------------------------------- A-25 합집합


def payloads_by_candidate(api: Api, doc_id: str) -> dict[str, dict[str, Any]]:
    """후보마다 자기 블록 + 공통 블록만 가진 payload(검토 건이 처리됐을 때의 모양)."""
    stored = api.ops.get_source_doc(doc_id)
    assert stored is not None and stored["plan_proposal"]
    blocks = {b["block_id"]: b for b in stored["plan_proposal"]["blocks"]}
    return {t["review_id"]: {"blocks": [blocks[i] for i in sorted(blocks, key=list(blocks).index)
                                        if i in set(t["candidate_block_ids"] or []) | set(t["common_block_ids"] or [])]}
            for t in api.ops.tasks_of_doc(doc_id)}


def text_view(api: Api, doc_id: str) -> SourceTextView:
    res = api.client.get(f"{DOCS}/{doc_id}/source/text")
    assert res.status_code == 200, res.text
    return SourceTextView.model_validate(res.json())


def test_a25_locations_are_the_union_of_all_candidates_blocks(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = confirmed(api)
    payloads = payloads_by_candidate(api, doc["doc_id"])
    assert all(len(p["blocks"]) == 4 for p in payloads.values())  # 후보마다 자기 1개 + 공통 3개
    monkeypatch.setattr(api.ops, "current_payloads", lambda ids: {r: payloads[r] for r in ids if r in payloads})
    locations = text_view(api, doc["doc_id"]).locations
    assert set(locations) == {"r1", "r2", "r4", "r5", "r6", "r7", "r8", "r9"}
    assert all(loc.line_start == loc.line_end == int(block[1:]) for block, loc in locations.items())  # csv 줄 범위(레코드 시작 줄)


def test_a25_text_documents_use_the_union_too(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = confirmed(api, SECTIONS)
    payloads = payloads_by_candidate(api, doc["doc_id"])
    monkeypatch.setattr(api.ops, "current_payloads", lambda ids: {r: payloads[r] for r in ids if r in payloads})
    union = {b["block_id"] for p in payloads.values() for b in p["blocks"]}
    assert len(payloads) == 2 and set(text_view(api, doc["doc_id"]).locations) == union


# ---------------------------------------------------------------- A-27 묶음


def test_a27_batch_shows_siblings_in_candidate_order(api: Api) -> None:
    created = post_archive(api, make_zip([("견적/" + TABLE, (api_source(TABLE)))]))
    assert created.status_code == 201, created.text
    batch = created.json()
    doc = batch["documents"][0]
    assert api.process(doc["doc_id"]).status_code == 202 and api.run() == 1
    assert confirm(api, doc["doc_id"]).status_code == 200
    got = api.client.get(f"{BATCHES}/{batch['batch_id']}").json()
    assert [d["candidate"]["candidate_no"] for d in got["documents"]] == [1, 2, 3, 4, 5]
    assert {d["relative_path"] for d in got["documents"]} == {"견적/" + TABLE}


def api_source(name: str) -> bytes:
    return (PROJECT_ROOT / "data" / "specs" / name).read_bytes()


# ---------------------------------------------------------------- A-09·A-33 문서 = 검토 건 전제


def test_a09_part_detail_lists_only_the_reviews_registered_under_that_part(api: Api) -> None:
    doc = confirmed(api)
    tasks = api.ops.tasks_of_doc(doc["doc_id"])
    part_no = "P-00000000001"
    api.ops.update_review_task(tasks[1]["review_id"], status="registered", part_no=part_no)
    products = api.services.ctx.products
    products.master.source_docs.setdefault(doc["doc_id"], set()).add(part_no)  # type: ignore[union-attr]
    documents = api.client.get(f"/api/v1/parts/{part_no}").json()["documents"]
    assert [d["review_id"] for d in documents] == [tasks[1]["review_id"]]  # 같은 문서의 다른 후보 4건은 나오지 않는다
    assert documents[0]["review_no"] == tasks[1]["review_no"]


def test_a33_proposal_list_shows_the_review_no_of_the_candidate_that_asked(api: Api) -> None:
    doc = confirmed(api)
    tasks = api.ops.tasks_of_doc(doc["doc_id"])
    store = api.services.proposals.store
    assert isinstance(store, SqlProposalStore) and isinstance(api.services.proposals, ProposalDeps)
    stage_proposal(store, api.ops, nut_draft(api_settings(), ONTOLOGY.compiled), ONTOLOGY.compiled,
                   review_id=tasks[2]["review_id"])
    items = api.client.get("/api/v1/ontology-proposals").json()["items"]
    assert [(i["review_id"], i["review_no"]) for i in items] == [(tasks[2]["review_id"], tasks[2]["review_no"])]
