"""운영 DB의 웹 부분(PRD 10.7절, Step 10): api_action·draft_edit, 문서 조회, 이전 파일에 컬럼 더하기."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import update

from registry.stores.ops_repo import ApiActionRow, NoDraftEdits, SqlOpsRepo


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def add_doc(ops: SqlOpsRepo, n: int, *, sha: str = "aa", status: str = "uploaded") -> tuple[str, str]:
    doc_id, review_id = f"D{n:025d}", f"R{n:025d}"
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename=f"f{n}.txt", path=f"p{n}",
                       sha256=sha, size_bytes=3, supplier="SupplierA", supplier_part_no=f"SP-{n}")
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id, status=status)  # type: ignore[arg-type]
    return doc_id, review_id


def test_source_doc_keeps_supplier_part_no_and_finds_earlier_same_hash(ops: SqlOpsRepo) -> None:
    first, _ = add_doc(ops, 1, sha="same")
    second, _ = add_doc(ops, 2, sha="same")
    add_doc(ops, 3, sha="other")
    doc = ops.get_source_doc(second)
    assert doc is not None and doc["supplier_part_no"] == "SP-2"
    earlier = ops.find_earlier_doc("same", second)
    assert earlier is not None and earlier["doc_id"] == first
    assert ops.find_earlier_doc("other", f"D{3:025d}") is None
    task = ops.task_of_doc(second)
    assert task is not None and task["review_id"] == f"R{2:025d}"


def test_create_action_is_idempotent(ops: SqlOpsRepo) -> None:
    _, rid = add_doc(ops, 1)
    first, created = ops.create_action(action_id=f"{rid}-r1", review_id=rid, review_round=1, kind="approve",
                                       request={"reviewer": "kim"})
    again, created_again = ops.create_action(action_id=f"{rid}-r1", review_id=rid, review_round=1, kind="reject",
                                             request={"reviewer": "lee"})
    assert (created, created_again) == (True, False)
    assert again == first and again["kind"] == "approve" and again["status"] == "queued"
    ops.update_action(f"{rid}-r1", status="done", result={"review_status": "registered"})
    latest = ops.latest_action(rid)
    assert latest is not None and latest["status"] == "done" and latest["result"] == {"review_status": "registered"}
    with pytest.raises(KeyError):
        ops.update_action(f"{rid}-r1", bogus=1)


def test_draft_edits_save_cancel_and_take_into_apply(ops: SqlOpsRepo) -> None:
    _, rid = add_doc(ops, 1)
    ops.save_draft_edits(rid, 1, {"material": "SUS304", "length": "30 mm"}, "kim")
    ops.save_draft_edits(rid, 1, {"length": "", "strengthGrade": None}, "lee")  # "" = 저장 취소, null = 값 없음으로 확정
    drafts = ops.list_draft_edits(rid)
    assert {k: d["value"] for k, d in drafts.items()} == {"material": "SUS304", "strengthGrade": None}
    assert drafts["strengthGrade"]["saved_by"] == "lee"

    action, created = ops.take_draft_edits_into_action(rid, action_id=f"{rid}-r1", review_round=1,
                                                       request={"reviewer": "kim", "review_round": 1})
    assert created and action["kind"] == "apply"
    assert action["request"]["edits"] == {"material": "SUS304", "strengthGrade": None}
    assert ops.list_draft_edits(rid) == {}
    ops.save_draft_edits(rid, 1, {"material": "SUS316"}, "kim")  # 반영을 넣은 뒤의 저장분은 그 작업에 섞이지 않는다
    again, created_again = ops.take_draft_edits_into_action(rid, action_id=f"{rid}-r1", review_round=1, request={})
    assert not created_again and again["request"]["edits"] == {"material": "SUS304", "strengthGrade": None}
    assert set(ops.list_draft_edits(rid)) == {"material"}


def test_take_without_drafts_raises(ops: SqlOpsRepo) -> None:
    _, rid = add_doc(ops, 1)
    with pytest.raises(NoDraftEdits):
        ops.take_draft_edits_into_action(rid, action_id=f"{rid}-r1", review_round=1, request={})
    assert ops.get_action(f"{rid}-r1") is None


def test_discard_draft_edits_keeps_them_in_review_action(ops: SqlOpsRepo) -> None:
    _, rid = add_doc(ops, 1)
    ops.save_draft_edits(rid, 1, {"material": "SUS304"}, "kim")
    ops.record_review_action(action_id=f"{rid}-r1", review_id=rid, review_round=1, reviewer="kim", action="reject",
                             payload={"action": "reject", "reject_reason": "NOT_PART"})
    assert ops.discard_draft_edits(rid, f"{rid}-r1") == {"material": "SUS304"}
    assert ops.list_draft_edits(rid) == {}
    payload = ops.list_review_actions(rid)[0]["payload"]
    assert payload == {"action": "reject", "reject_reason": "NOT_PART", "discarded_edits": {"material": "SUS304"}}
    assert ops.discard_draft_edits(rid, f"{rid}-r1") == {}  # 비어 있으면 아무것도 하지 않는다


def test_list_documents_filters_and_pages_newest_first(ops: SqlOpsRepo) -> None:
    ids = [add_doc(ops, n, status="in_review" if n % 2 else "uploaded")[1] for n in range(1, 6)]
    rows, total = ops.list_documents(status=None, page=1, size=2)
    assert total == 5 and [r["review_id"] for r in rows] == [ids[4], ids[3]]
    rows, total = ops.list_documents(status="in_review", page=2, size=2)
    assert total == 3 and [r["review_id"] for r in rows] == [ids[0]]


def test_documents_by_ids_skips_unknown(ops: SqlOpsRepo) -> None:
    doc_id, rid = add_doc(ops, 1)
    rows = ops.documents_by_ids([doc_id, "NOT-IN-THIS-DB"])
    assert [(r["doc_id"], r["review_id"], r["filename"]) for r in rows] == [(doc_id, rid, "f1.txt")]


def make_pre_step10_file(path: Path) -> None:
    """Step 10 전 모양의 운영 DB 파일(source_doc에 supplier_part_no 없음, 문서 1건)."""
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE source_doc (doc_id VARCHAR(26) PRIMARY KEY, doc_no VARCHAR(32), filename VARCHAR, "
                     "path VARCHAR, sha256 VARCHAR(64), size_bytes INTEGER, supplier VARCHAR, uploaded_at VARCHAR)")
        conn.execute("INSERT INTO source_doc VALUES ('D1', 'doc-0001', 'a.txt', 'a', 'x', 1, NULL, '2026-10-30')")
    conn.close()


def snapshot(path: Path) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]], list[tuple[object, ...]]]:
    """테이블 정의(sqlite_master), source_doc 컬럼, source_doc 행."""
    conn = sqlite3.connect(path)
    try:
        return (conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall(),
                conn.execute("PRAGMA table_info(source_doc)").fetchall(),
                conn.execute("SELECT * FROM source_doc ORDER BY doc_id").fetchall())
    finally:
        conn.close()


def open_once(path: Path) -> None:
    """엔진을 처음 만들 때 create_all + _add_missing_columns가 돈다(엔진은 처음 쓸 때 만든다)."""
    repo = SqlOpsRepo(f"sqlite:///{path.as_posix()}")
    try:
        repo.get_source_doc("D1")
    finally:
        repo.close()


@pytest.mark.parametrize("pre_step10", [False, True], ids=["new_file", "pre_step10_file"])
def test_add_missing_columns_is_idempotent(tmp_path: Path, pre_step10: bool) -> None:
    """새 파일·Step 10 전 파일 모두 컬럼이 하나 생기고, 두 번 열어도 정의·행이 같다(이미 있으면 건너뛴다)."""
    path = tmp_path / "ops.sqlite"
    if pre_step10:
        make_pre_step10_file(path)
    open_once(path)
    first = snapshot(path)
    open_once(path)
    assert snapshot(path) == first
    assert [c[1] for c in first[1]].count("supplier_part_no") == 1
    for column in ("storage_key", "batch_id", "relative_path"):  # CR-006 컬럼 셋도 한 번씩
        assert [c[1] for c in first[1]].count(column) == 1, column
    repo = SqlOpsRepo(f"sqlite:///{path.as_posix()}")
    try:
        doc = repo.get_source_doc("D1")
        assert (doc is not None and doc["supplier_part_no"] is None) if pre_step10 else doc is None
    finally:
        repo.close()
    path.unlink()  # 닫았으므로 지울 수 있다(Windows)


# ---------------------------------------------------------------- CR-006: 보관 키·묶음 업로드


def test_source_doc_storage_fields_and_conditional_set_storage_key(ops: SqlOpsRepo) -> None:
    doc_id, _ = add_doc(ops, 1)
    doc = ops.get_source_doc(doc_id)
    assert doc is not None and (doc["storage_key"], doc["batch_id"], doc["relative_path"]) == (None, None, None)
    assert ops.set_storage_key(doc_id, f"{doc_id}.txt") is True
    assert ops.set_storage_key(doc_id, "OTHER.txt") is False  # null인 행만 바꾼다
    assert ops.set_storage_key("NOT-IN-THIS-DB", "X.txt") is False
    doc = ops.get_source_doc(doc_id)
    assert doc is not None and doc["storage_key"] == f"{doc_id}.txt"
    assert [r["storage_key"] for r in ops.documents_by_ids([doc_id])] == [f"{doc_id}.txt"]
    second, _ = add_doc(ops, 2)
    assert [d["doc_id"] for d in ops.list_source_docs()] == [doc_id, second]


def add_batch_doc(ops: SqlOpsRepo, n: int, batch_id: str, relative_path: str) -> str:
    doc_id, review_id = f"D{n:025d}", f"R{n:025d}"
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename=relative_path.rsplit("/", 1)[-1],
                       path=f"p{n}", sha256="s", size_bytes=1, supplier=None, storage_key=f"{doc_id}.md",
                       batch_id=batch_id, relative_path=relative_path)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id, status="uploaded")
    return review_id


def test_upload_batch_lifecycle_and_lookups(ops: SqlOpsRepo) -> None:
    ops.add_upload_batch(batch_id="B1", kind="archive", filename="pack.zip", storage_key="archives/B1.zip",
                         sha256="h", size_bytes=10, supplier="SupplierA")
    ops.add_upload_batch(batch_id="B2", kind="folder", filename="dir", storage_key=None, sha256=None,
                         size_bytes=None, supplier=None)
    started = ops.get_upload_batch("B1")
    assert started is not None and (started["status"], started["member_count"], started["skipped"]) == (
        "registering", 0, [])
    later = add_batch_doc(ops, 1, "B1", "pack/b.md")
    first = add_batch_doc(ops, 2, "B1", "pack/A.md")
    add_batch_doc(ops, 3, "B2", "dir/c.md")
    skipped = [{"path": ".DS_Store", "reason": "system_file"}, {"path": "x.pdf", "reason": "unsupported_type"}]
    ops.finish_upload_batch("B1", member_count=2, skipped=skipped)
    done = ops.get_upload_batch("B1")
    assert done is not None and (done["status"], done["member_count"], done["skipped"]) == ("complete", 2, skipped)
    assert ops.get_upload_batch("NONE") is None
    assert set(ops.upload_batches_by_ids(["B1", "B2", "NONE", "B1"])) == {"B1", "B2"}
    assert ops.upload_batches_by_ids([]) == {}
    assert [b["batch_id"] for b in ops.list_upload_batches(status="registering")] == ["B2"]
    assert [b["batch_id"] for b in ops.list_upload_batches()] == ["B1", "B2"]
    assert [t["review_id"] for t in ops.tasks_of_batch("B1")] == [first, later]  # relative_path(casefold) 순
    assert ops.tasks_of_batch("NONE") == []
    with pytest.raises(KeyError):
        ops.finish_upload_batch("NONE", member_count=0, skipped=[])


def test_latest_action_ties_in_a_round_pick_the_later_one(ops: SqlOpsRepo) -> None:
    """같은 라운드의 작업이 여럿이면 나중에 만든 것(B2-FIX-B 동점 규칙). 단건·묶음 읽기가 같은 것을 고른다."""
    _, rid = add_doc(ops, 1)
    _, other = add_doc(ops, 2)
    for action_id, created in ((f"{rid}-b", "2026-11-01T00:00:01+00:00"), (f"{rid}-a", "2026-11-01T00:00:02+00:00"),
                               (f"{rid}-old", "2026-11-01T00:00:09+00:00")):
        ops.create_action(action_id=action_id, review_id=rid, review_round=0 if action_id.endswith("old") else 1,
                          kind="apply", request={})
        with ops.write_session() as s:  # 만든 시각은 update_action으로 못 바꾼다(테스트가 순서를 정한다)
            s.execute(update(ApiActionRow).where(ApiActionRow.action_id == action_id).values(created_at=created))
    latest = ops.latest_action(rid)
    assert latest is not None and latest["action_id"] == f"{rid}-a"  # 라운드가 먼저, 같은 라운드면 만든 시각
    assert ops.latest_actions([rid, other]) == {rid: latest}


def test_earlier_docs_skips_self_and_picks_the_first_other(ops: SqlOpsRepo) -> None:
    first, _ = add_doc(ops, 1, sha="same")
    second, _ = add_doc(ops, 2, sha="same")
    third, _ = add_doc(ops, 3, sha="same")
    alone, _ = add_doc(ops, 4, sha="alone")
    found = ops.earlier_docs({first: "same", second: "same", third: "same", alone: "alone"})
    assert {k: v["doc_id"] for k, v in found.items()} == {first: second, second: first, third: first}
    for doc_id, sha in ((first, "same"), (second, "same"), (third, "same")):
        assert found[doc_id] == ops.find_earlier_doc(sha, doc_id)
