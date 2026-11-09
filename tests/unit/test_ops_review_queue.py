"""운영 DB의 CR-004 기록·대기열(U1, 4.4절): 새 표 new_part_event·review_task 열 넷, record_payload·record_registration 인자,
대기열 조회(recheck_hints·draft_edit_counts·list_review_queue·review_queue_counts), SQL과 Python 정의(review_queue)의 동등 표본.
파일 SQLite(WAL·BEGIN IMMEDIATE, 저장점이 바깥 트랜잭션에 묶인다)로 본다. Neo4j 없이."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from sqlalchemy import Engine, inspect, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateTable

from registry.contracts import QUEUE_TAB_GROUPS, QueueGroup
from registry.ids import new_ulid
from registry.review_queue import effective_group, matches
from registry.stores import ops_repo
from registry.stores.ops_repo import NewPartEventRow, ReviewTaskRecord, SourceDocRow, SqlOpsRepo

FAMILY, M8, M10 = "Bolt", "Bolt|threadSize=M8", "Bolt|threadSize=M10"
NEW_PART = {"class_code": "HexBolt", "family_root": FAMILY, "blocking_key": M8, "ontology_version": "0.1.0"}
GROUPS: tuple[QueueGroup, ...] = get_args(QueueGroup)


def _url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "ops.sqlite"


@pytest.fixture
def ops(db: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(_url(db))
    yield repo
    repo.close()


def add_task(ops: SqlOpsRepo, status: str = "in_review", *, supplier: str | None = None, class_code: str | None = None,
             uploaded_at: str | None = None, **fields: Any) -> str:
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="x.md", path="x.md",
                       sha256="0" * 64, size_bytes=1, supplier=supplier)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    ops.update_review_task(review_id, class_code=class_code, **fields)
    if uploaded_at is not None:
        with ops.write_session() as s:
            row = s.get(SourceDocRow, doc_id)
            assert row is not None
            row.uploaded_at = uploaded_at
    return review_id


def add_event(ops: SqlOpsRepo, *, review_id: str | None = None, part_no: str = "P-1", family_root: str = FAMILY,
              blocking_key: str | None = M8) -> int:
    """사건 한 건을 바로 넣는다(등록 순서 7 없이). 새 id를 돌려준다."""
    with ops.write_session() as s:
        row = NewPartEventRow(review_id=review_id or new_ulid(), part_no=part_no, class_code="HexBolt",
                              family_root=family_root, blocking_key=blocking_key, ontology_version="0.1.0")
        s.add(row)
        s.flush()
        return row.id


def events(ops: SqlOpsRepo) -> list[dict[str, Any]]:
    with ops.read_session() as s:
        return [{"id": r.id, "review_id": r.review_id, "part_no": r.part_no, "family_root": r.family_root,
                 "blocking_key": r.blocking_key, "class_code": r.class_code, "ontology_version": r.ontology_version}
                for r in s.scalars(select(NewPartEventRow).order_by(NewPartEventRow.id))]


def task(ops: SqlOpsRepo, review_id: str) -> ReviewTaskRecord:
    found = ops.get_review_task(review_id)
    assert found is not None
    return found


def scope(ops: SqlOpsRepo, review_id: str) -> tuple[Any, ...]:
    t = task(ops, review_id)
    return t["queue_group"], t["dedupe_family"], t["dedupe_blocking_key"], t["dedupe_watermark"]


# ---------------------------------------------------------------------------- 스키마


def _columns(engine: Engine, table: str) -> dict[str, str]:
    return {c["name"]: str(c["type"]) for c in inspect(engine).get_columns(table)}


def test_new_table_and_columns_on_a_new_db(ops: SqlOpsRepo) -> None:
    insp = inspect(ops.engine)
    assert set(_columns(ops.engine, "new_part_event")) == {"id", "review_id", "part_no", "class_code", "family_root",
                                                           "blocking_key", "ontology_version", "created_at"}
    assert ("uq_new_part_event_review", ["review_id"]) in [(u["name"], u["column_names"])
                                                          for u in insp.get_unique_constraints("new_part_event")]
    assert ("ix_new_part_event_family", ["family_root", "id"]) in [(i["name"], i["column_names"])
                                                                   for i in insp.get_indexes("new_part_event")]
    columns = _columns(ops.engine, "review_task")
    assert {k: columns[k] for k in ("queue_group", "dedupe_family", "dedupe_blocking_key", "dedupe_watermark")} == {
        "queue_group": "VARCHAR(16)", "dedupe_family": "VARCHAR", "dedupe_blocking_key": "VARCHAR",
        "dedupe_watermark": "INTEGER"}


def test_new_part_event_ddl_autoincrement_on_sqlite_only() -> None:
    """6.2 (b): SQLite는 AUTOINCREMENT라 지운 행의 번호를 다시 쓰지 않는다. PostgreSQL DDL에는 SQLite 문법이 없다."""
    table = NewPartEventRow.__table__
    assert "AUTOINCREMENT" in str(CreateTable(table).compile(dialect=sqlite.dialect()))  # type: ignore[arg-type]
    pg = str(CreateTable(table).compile(dialect=postgresql.dialect()))  # type: ignore[arg-type]
    assert "AUTOINCREMENT" not in pg and "CONSTRAINT uq_new_part_event_review UNIQUE (review_id)" in pg


def make_pre_cr004_file(path: Path) -> str:
    """CR-004 전 모양(review_task에 새 열 넷이 없음, 검토 건 1건)의 운영 DB 파일. 그 review_id."""
    first = SqlOpsRepo(_url(path))
    review_id = add_task(first)
    first.close()
    conn = sqlite3.connect(path)
    try:
        for column in ("queue_group", "dedupe_family", "dedupe_blocking_key", "dedupe_watermark"):
            conn.execute(f"ALTER TABLE review_task DROP COLUMN {column}")  # 테스트 파일 준비(고정 열 이름)
        conn.execute("DROP TABLE new_part_event")
        conn.commit()
    finally:
        conn.close()
    return review_id


def test_old_file_gets_the_new_columns_and_table(db: Path) -> None:
    review_id = make_pre_cr004_file(db)
    repo = SqlOpsRepo(_url(db))
    try:
        assert scope(repo, review_id) == (None, None, None, None)  # 옛 행은 null
        assert "new_part_event" in inspect(repo.engine).get_table_names()
        before = {t: _columns(repo.engine, t) for t in ("review_task", "new_part_event")}
    finally:
        repo.close()
    again = SqlOpsRepo(_url(db))  # 다시 열어도 그대로(이미 있으면 건너뛴다)
    try:
        assert {t: _columns(again.engine, t) for t in ("review_task", "new_part_event")} == before
    finally:
        again.close()


def test_add_missing_columns_skips_a_cr004_column_added_meanwhile(ops: SqlOpsRepo,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """(db R4) 처음 확인 때 없던 queue_group을 다른 프로세스가 먼저 더했다: ALTER가 duplicate column으로 실패하면 다시 살펴보고
    넘어간다(열이 정말 없을 때만 다시 던지는 경로는 test_ops_concurrency가 본다)."""
    engine = ops.engine  # 엔진을 먼저 만든다(만들 때도 _add_missing_columns가 돈다)
    real = ops_repo._has_column
    seen: list[str] = []

    def stale_once(engine: Engine, table: str, column: str) -> bool:
        seen.append(column)
        return False if column == "queue_group" and seen.count(column) == 1 else real(engine, table, column)

    monkeypatch.setattr(ops_repo, "_has_column", stale_once)
    ops_repo._add_missing_columns(engine, engine.execution_options(**{ops_repo.WRITE_OPTION: True}))
    assert seen.count("queue_group") == 2  # 처음 확인(없음) → ALTER 실패(duplicate column) → 다시 살펴봄(있음)


# ---------------------------------------------------------------------------- record_payload(D3·D12)


def test_record_payload_writes_group_scope_and_watermark_in_one_call(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    ops.record_payload(review_id, 1, {"review_round": 1}, queue_group="approvable",
                       dedupe={"family_root": FAMILY, "blocking_key": M8, "watermark": 7})
    assert scope(ops, review_id) == ("approvable", FAMILY, M8, 7)
    assert ops.current_payload(review_id) == {"review_round": 1}


def test_record_payload_keeps_the_stored_watermark_when_dedupe_did_not_run(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    ops.record_payload(review_id, 1, {}, queue_group="approvable",
                       dedupe={"family_root": FAMILY, "blocking_key": M8, "watermark": 7})
    ops.record_payload(review_id, 2, {}, queue_group="blocked",
                       dedupe={"family_root": FAMILY, "blocking_key": M10, "watermark": None})
    assert scope(ops, review_id) == ("blocked", FAMILY, M10, 7)  # 범위는 지금 값, 워터마크는 옛 값(v2 25 D1)


def test_record_payload_writes_zero_when_no_watermark_was_ever_stored(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    ops.record_payload(review_id, 1, {}, dedupe={"family_root": FAMILY, "blocking_key": None, "watermark": None})
    assert scope(ops, review_id) == (None, FAMILY, None, 0)


def test_record_payload_clears_an_old_scope(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    ops.record_payload(review_id, 1, {}, dedupe={"family_root": FAMILY, "blocking_key": M8, "watermark": 3})
    ops.record_payload(review_id, 2, {}, dedupe={"family_root": None, "blocking_key": None, "watermark": None})
    assert scope(ops, review_id) == (None, None, None, 3)


def test_record_payload_without_new_arguments_leaves_the_task(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    ops.record_payload(review_id, 1, {}, queue_group="blocked",
                       dedupe={"family_root": FAMILY, "blocking_key": M8, "watermark": 3})
    ops.record_payload(review_id, 2, {"x": 1})
    assert scope(ops, review_id) == ("blocked", FAMILY, M8, 3)
    assert ops.current_payload(review_id) == {"x": 1}


def test_record_payload_without_review_task_writes_only_the_payload(ops: SqlOpsRepo) -> None:
    """Studio 직접 입력처럼 운영 DB에 검토 건이 없으면 payload만 남는다."""
    ops.record_payload("R-studio", 1, {"y": 1}, queue_group="approvable",
                       dedupe={"family_root": FAMILY, "blocking_key": M8, "watermark": 0})
    assert ops.current_payload("R-studio") == {"y": 1}
    assert ops.get_review_task("R-studio") is None


# ---------------------------------------------------------------------------- record_registration(D4)


def test_record_registration_writes_one_new_part_event(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    assert ops.new_part_watermark() == 0
    ops.record_registration(review_id, "P-00000000004", {}, [], new_part=NEW_PART)
    ops.record_registration(review_id, "P-00000000004", {}, [], new_part=NEW_PART)  # 재실행 멱등
    found = events(ops)
    assert [(e["review_id"], e["part_no"], e["family_root"], e["blocking_key"], e["class_code"]) for e in found] == [
        (review_id, "P-00000000004", FAMILY, M8, "HexBolt")]
    assert ops.new_part_watermark() == found[0]["id"]
    assert task(ops, review_id)["status"] == "registered"


def test_record_registration_with_existing_event_still_commits_registration(ops: SqlOpsRepo) -> None:
    """(db D3) 같은 review_id 사건이 이미 있으면(reconcile --apply와 등록 재실행이 겹침) 저장점만 되돌리고 등록 기록은 커밋한다."""
    review_id = add_task(ops)
    add_event(ops, review_id=review_id, part_no="P-00000000004")
    ops.record_registration(review_id, "P-00000000004", {"length": 30.0},
                            [{"event_key": f"{review_id}:length:register", "review_id": review_id, "prop_key": "length",
                              "stage": "register", "review_round": 1, "retry_count": 0, "actor": "system"}],
                            new_part=NEW_PART)
    assert task(ops, review_id)["status"] == "registered"
    assert ops.get_evidence(review_id)["length"]["final_value"] == 30.0
    assert len(ops.list_evidence_events(review_id)) == 1
    assert len(events(ops)) == 1


def test_record_registration_without_new_part_writes_no_event(ops: SqlOpsRepo) -> None:
    review_id = add_task(ops)
    ops.record_registration(review_id, "P-00000000001", {}, [])  # 연결(link)
    assert events(ops) == [] and ops.new_part_watermark() == 0


# ---------------------------------------------------------------------------- 대기열 조회


def test_recheck_hints_cap_total_order_and_watermark(ops: SqlOpsRepo) -> None:
    b = add_task(ops)
    old = add_event(ops, part_no="P-old")
    ops.update_review_task(b, dedupe_family=FAMILY, dedupe_blocking_key=M8, dedupe_watermark=old)
    for n in range(1, 8):
        add_event(ops, part_no=f"P-{n}")
    hints = ops.recheck_hints([b], 5)
    assert hints == {b: (["P-1", "P-2", "P-3", "P-4", "P-5"], 7)}  # 워터마크 이하(P-old) 제외, id순 앞 5개, 전체 7
    assert ops.recheck_hints([b], 2) == {b: (["P-1", "P-2"], 7)}
    assert ops.recheck_hints([], 5) == {}


def test_recheck_hints_skip_reviews_without_events_or_not_in_review(ops: SqlOpsRepo) -> None:
    quiet = add_task(ops, dedupe_family=FAMILY, dedupe_blocking_key=M10, dedupe_watermark=0)
    done = add_task(ops, "registered", dedupe_family=FAMILY, dedupe_blocking_key=M8, dedupe_watermark=0)
    add_event(ops)
    assert ops.recheck_hints([quiet, done, "R-unknown"], 5) == {}


def test_draft_edit_counts(ops: SqlOpsRepo) -> None:
    a, b = add_task(ops), add_task(ops)
    ops.save_draft_edits(a, 1, {"length": 30, "pitch": 1.25}, "kim")
    assert ops.draft_edit_counts([a, b]) == {a: 2}
    assert ops.draft_edit_counts([]) == {}


@pytest.fixture
def queue(ops: SqlOpsRepo) -> dict[str, str]:
    """in_review 다섯 + 그 밖의 상태 하나. 업로드 시각은 이름 순."""
    rows = {
        "t1": add_task(ops, supplier="SupplierA", class_code="HexBolt", uploaded_at="2026-11-01T00:00:01",
                       queue_group="approvable"),
        "t2": add_task(ops, supplier="SupplierB", class_code="HexBolt", uploaded_at="2026-11-01T00:00:02",
                       queue_group="blocked"),
        "t3": add_task(ops, supplier="SupplierA", class_code="CarriageBolt", uploaded_at="2026-11-01T00:00:03",
                       queue_group="link_required"),
        "t4": add_task(ops, supplier=None, class_code=None, uploaded_at="2026-11-01T00:00:04",
                       queue_group="class_pending"),
        "t5": add_task(ops, supplier="SupplierA", class_code="HexBolt", uploaded_at="2026-11-01T00:00:05"),  # 이전 전
        "done": add_task(ops, "registered", supplier="SupplierA", class_code="HexBolt",
                         uploaded_at="2026-11-01T00:00:00", queue_group="approvable"),
    }
    ops.save_draft_edits(rows["t3"], 1, {"length": 30}, "kim")  # link_required + 저장분 → pending_edits
    return rows


def _ids(ops: SqlOpsRepo, rows: dict[str, str], **query: Any) -> tuple[list[str], int]:
    params: dict[str, Any] = {"groups": None, "include_unsummarized": True, "class_codes": None, "supplier": None,
                              "order": "oldest", "page": 1, "size": 50, **query}
    found, total = ops.list_review_queue(**params)
    names = {v: k for k, v in rows.items()}
    return [names[t["review_id"]] for t in found], total


def test_list_review_queue_tabs_and_groups(ops: SqlOpsRepo, queue: dict[str, str]) -> None:
    assert _ids(ops, queue) == (["t1", "t2", "t3", "t4", "t5"], 5)  # '전체' 탭: in_review만, 이전 전 포함
    assert _ids(ops, queue, groups=QUEUE_TAB_GROUPS["approvable"], include_unsummarized=False) == (["t1"], 1)
    assert _ids(ops, queue, groups=QUEUE_TAB_GROUPS["needs_action"], include_unsummarized=False) == (
        ["t2", "t3", "t4"], 3)
    assert _ids(ops, queue, groups={"pending_edits"}, include_unsummarized=False) == (["t3"], 1)
    assert _ids(ops, queue, groups={"link_required"}, include_unsummarized=False) == ([], 0)
    assert _ids(ops, queue, groups=None, include_unsummarized=False) == (["t1", "t2", "t3", "t4"], 4)
    assert _ids(ops, queue, groups=set(), include_unsummarized=True) == (["t5"], 1)


def test_list_review_queue_filters_order_and_pages(ops: SqlOpsRepo, queue: dict[str, str]) -> None:
    assert _ids(ops, queue, class_codes=["HexBolt"]) == (["t1", "t2", "t5"], 3)
    assert _ids(ops, queue, class_codes=["HexBolt", "CarriageBolt"]) == (["t1", "t2", "t3", "t5"], 4)
    assert _ids(ops, queue, class_codes=[]) == ([], 0)  # 모르는 클래스 → 빈 목록 → 0건
    assert _ids(ops, queue, supplier="SupplierA") == (["t1", "t3", "t5"], 3)
    assert _ids(ops, queue, order="newest") == (["t5", "t4", "t3", "t2", "t1"], 5)
    assert _ids(ops, queue, size=2, page=2) == (["t3", "t4"], 5)
    assert _ids(ops, queue, size=2, page=3) == (["t5"], 5)
    with pytest.raises(ValueError):
        _ids(ops, queue, order="random")


def test_list_review_queue_records_carry_the_new_fields(ops: SqlOpsRepo, queue: dict[str, str]) -> None:
    found, _ = ops.list_review_queue(groups={"approvable"}, include_unsummarized=False, class_codes=None,
                                     supplier=None, order="oldest", page=1, size=10)
    assert [(t["queue_group"], t["dedupe_family"]) for t in found] == [("approvable", None)]


def test_review_queue_counts(ops: SqlOpsRepo, queue: dict[str, str]) -> None:
    b = queue["t1"]
    ops.update_review_task(b, dedupe_family=FAMILY, dedupe_blocking_key=None, dedupe_watermark=0)
    add_event(ops)
    counts = ops.review_queue_counts(class_codes=None, supplier=None)
    assert counts == {"class_pending": 1, "blocked": 1, "pending_edits": 1, "agent_approved": 0, "link_required": 0,
                      "approvable": 1, "unsummarized": 1, "recheck": 1}
    assert sum(counts[g] for g in GROUPS) + counts["unsummarized"] == 5  # = in_review 전체
    assert ops.review_queue_counts(class_codes=["HexBolt"], supplier="SupplierA") == {
        "class_pending": 0, "blocked": 0, "pending_edits": 0, "agent_approved": 0, "link_required": 0,
        "approvable": 1, "unsummarized": 1, "recheck": 1}
    assert ops.review_queue_counts(class_codes=[], supplier=None) == dict.fromkeys(counts, 0)


# ---------------------------------------------------------------------------- SQL ↔ Python 동등 표본(v2 db R2·R3)


def test_recheck_sql_matches_python_definition(ops: SqlOpsRepo) -> None:
    """4.4절 재확인 조건의 표본마다 recheck_hints·counts.recheck가 review_queue.matches와 같다."""
    b_self = new_ulid()
    for review_id, family, key in [(None, FAMILY, M8), (None, FAMILY, M10), (None, "Nut", "Nut|threadSize=M8"),
                                   (None, FAMILY, None), (b_self, FAMILY, M8), (None, FAMILY, M8)]:
        add_event(ops, review_id=review_id, part_no=f"P-{len(events(ops)) + 1}", family_root=family, blocking_key=key)
    scopes = [
        (FAMILY, M8, 0),  # 같은 계열·같은 키
        (FAMILY, None, 1),  # B 키 null = 계열 전체(사건 키 null 포함)
        (FAMILY, M8, 5),  # 워터마크 경계: id = W 제외, W + 1 포함
        (FAMILY, M8, 6),  # 워터마크 뒤 사건 없음
        (None, None, 0),  # 범위 null
        ("Nut", "Nut|threadSize=M8", 0),  # 다른 계열
        (FAMILY, M10, 2),  # 다른 키 + 경계
        (FAMILY, M8, None),  # 워터마크 null
    ]
    in_review = [add_task(ops, dedupe_family=f, dedupe_blocking_key=k, dedupe_watermark=w) for f, k, w in scopes]
    with ops.write_session() as s:  # 자기 자신 사건(5번)의 주인. review_id를 b_self로 맞춘다
        row = s.get(ops_repo.ReviewTaskRow, in_review[0])
        assert row is not None
        row.review_id = b_self
    in_review[0] = b_self
    ended = add_task(ops, "registered", dedupe_family=FAMILY, dedupe_blocking_key=None, dedupe_watermark=0)
    all_events = events(ops)
    expected = {}
    for review_id in in_review:
        hits = [e["part_no"] for e in all_events if matches(task(ops, review_id), e)]
        if hits:
            expected[review_id] = (hits, len(hits))
    assert ops.recheck_hints([*in_review, ended], 100) == expected
    assert ops.review_queue_counts(class_codes=None, supplier=None)["recheck"] == len(expected)
    assert expected[b_self] == (["P-1", "P-6"], 2)  # 자기 자신(P-5)·다른 키·키 null 제외
    assert len(expected) == 4  # 표본이 참·거짓을 모두 갖는다


def test_effective_group_sql_matches_python_definition(ops: SqlOpsRepo) -> None:
    """묶음 전부(CR-012 뒤 여섯) × 저장분 있음·없음 × queue_group null에서 SQL 유효 묶음이 review_queue.effective_group과 같다."""
    rows: dict[str, tuple[QueueGroup | None, bool]] = {}
    for group in (*GROUPS, None):
        for pending in (False, True):
            review_id = add_task(ops, queue_group=group)
            if pending:
                ops.save_draft_edits(review_id, 1, {"length": 30}, "kim")
            rows[review_id] = (group, pending)
    expected = {review_id: effective_group(g, p) for review_id, (g, p) in rows.items()}
    counts = ops.review_queue_counts(class_codes=None, supplier=None)
    for group in GROUPS:
        found, total = ops.list_review_queue(groups={group}, include_unsummarized=False, class_codes=None,
                                             supplier=None, order="oldest", page=1, size=50)
        want = {r for r, g in expected.items() if g == group}
        assert {t["review_id"] for t in found} == want and total == counts[group] == len(want), group
    assert counts["unsummarized"] == sum(1 for g in expected.values() if g is None) == 2
