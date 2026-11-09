"""온톨로지 제안 테스트 도구(CR-003 U5): 너트 픽스처의 정규형 제안과, 운영 DB에 그 제안 행을 원하는 상태로 두기.

제안 테스트의 기준 온톨로지는 BASE_DIR(tests/fixtures/proposals/base_ontology)다. 너트 계열이 실제로 생긴(KAN-112) 뒤에도
"없는 클래스를 제안하는 흐름"을 너트 사양서로 시험하려고, 너트를 더하기 전의 tests/fixtures/ontology를 고정해 둔 사본이다.
실제 원본과 같을 필요는 없다(tests/fixtures/ontology만 원본의 복사본이다). expected/는 이 사본에 너트 제안을 적용한 결과다.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from registry.config import PROJECT_ROOT, Settings
from registry.ids import new_ulid
from registry.llm.schemas import OntologyProposalOutput
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.proposals.draft import ProposalDraft, build_draft, new_codes
from registry.proposals.records import ProposalRecord, ProposalStatus, proposal_key
from registry.stores.ops_repo import OpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.ontology_util import compile_dir

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "proposals"
NUT_SPEC = FIXTURES / "nut_spec.md"
NUT_GOLD = FIXTURES / "nut_spec.llm.json"
LOCK_NUT_SPEC = FIXTURES / "lock_nut_spec.md"  # 너트 계열이 있는 실제 원본에 대한 제안(데모 예시, KAN-112)
LOCK_NUT_GOLD = FIXTURES / "lock_nut_spec.llm.json"
BASE_DIR = FIXTURES / "base_ontology"  # 제안 테스트의 기준 온톨로지(너트 계열이 없다)
BASE_SOURCE = FileOntologySource(BASE_DIR)
BASE = compile_dir(BASE_DIR)  # 제안 테스트의 기준 스냅샷
EXPECTED = FIXTURES / "expected"  # apply 결정성 기대 바이트(lf/·crlf/). 원본은 BASE_DIR
PROPOSAL_ID = "01JD3A9Z8K7M6N5P4Q3R2S1T0V"  # 기대 바이트의 조각 주석에 들어가는 id


def compiled(src: Path, settings: Settings) -> CompiledOntology:
    return compile_ontology(src, issue_levels=settings.issue_levels)


def copy_source(dst: Path, *, crlf: bool = False) -> Path:
    """BASE_DIR를 dst에 복사한다. crlf면 모든 파일의 줄 끝을 CRLF로(Windows 작업 트리, E34)."""
    shutil.copytree(BASE_DIR, dst)
    if crlf:
        for path in dst.rglob("*"):
            if path.is_file():
                path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    return dst


def snapshot_bytes(src: Path) -> dict[str, bytes]:
    return {p.relative_to(src).as_posix(): p.read_bytes() for p in sorted(src.rglob("*")) if p.is_file()}


def nut_output() -> OntologyProposalOutput:
    data = json.loads(NUT_GOLD.read_text(encoding="utf-8"))
    return OntologyProposalOutput.model_validate(data["ontology_proposal"][0])


def nut_draft(settings: Settings, current: CompiledOntology) -> ProposalDraft:
    """너트 사양서를 운영 파서로 읽은 블록과 가짜 LLM 응답으로 만든 정규형(서비스가 만드는 것과 같다)."""
    blocks = build_parsers(settings.upload, settings.split).parse(NUT_SPEC)
    return build_draft(nut_output(), prompt_blocks={b["block_id"]: b for b in blocks}, current=current,
                       cfg=settings.ontology_proposal).draft


def lock_nut_draft(settings: Settings, current: CompiledOntology) -> ProposalDraft:
    """풀림방지너트 사양서 + 가짜 LLM 응답의 정규형 제안(데모 예시와 같은 짝). 실제 원본(너트 계열 있음)에서 draft다."""
    data = json.loads(LOCK_NUT_GOLD.read_text(encoding="utf-8"))
    output = OntologyProposalOutput.model_validate(data["ontology_proposal"][0])
    blocks = build_parsers(settings.upload, settings.split).parse(LOCK_NUT_SPEC)
    return build_draft(output, prompt_blocks={b["block_id"]: b for b in blocks}, current=current,
                       cfg=settings.ontology_proposal).draft


def stage_review(ops: OpsRepo, *, status: str = "in_review") -> tuple[str, str]:
    """운영 DB에 검토 건 하나(문서 포함). (review_id, doc_id)."""
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="nut_spec.md", path="nut_spec.md",
                       sha256="0" * 64, size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id, status=status)
    return review_id, doc_id


def stage_proposal(store: SqlProposalStore, ops: OpsRepo, draft: ProposalDraft, current: CompiledOntology, *,
                   status: ProposalStatus = "draft", proposal_id: str = PROPOSAL_ID, review_id: str | None = None,
                   decided_by: str = "admin", **fields: Any) -> ProposalRecord:
    """검토 건의 제안 행을 실행기 결과(draft·invalid)처럼 쓴 뒤 원하는 상태까지 전이 표대로 옮긴다."""
    if review_id is None:
        review_id, doc_id = stage_review(ops)
    else:
        task = ops.get_review_task(review_id)
        assert task is not None
        doc_id = task["doc_id"]
    record, created = store.request(proposal_id=proposal_id, proposal_key=proposal_key(review_id, 1, current.version, "1"),
                                    review_id=review_id, doc_id=doc_id, review_round=1, base_version=current.version,
                                    prompt_version="1", requested_by="kim")
    assert created
    result: ProposalStatus = "invalid" if status == "invalid" else "draft"
    assert store.transition(proposal_id, from_={"queued"}, to="running")
    assert store.transition(proposal_id, from_={"running"}, to=result, draft=draft.model_dump(mode="json"),
                            check_result={"errors": [], "warnings": [], "impacts": []},
                            new_codes=list(new_codes(draft, current)), target_class=draft.target_class)
    if status in ("approved", "applied"):
        assert store.transition(proposal_id, from_={"draft"}, to="approved", decided_by=decided_by,
                                decided_at="2026-11-01T00:00:00+00:00", target_version=fields.pop("target_version", "0.4.0"))
    if status == "applied":
        assert store.transition(proposal_id, from_={"approved"}, to="applied", **fields)
    elif status in ("rejected", "superseded"):
        extra = {"decided_by": decided_by} if status == "rejected" else {}
        assert store.transition(proposal_id, from_={result}, to=status, **extra, **fields)
    found = store.get(proposal_id)
    assert found is not None and found.status == status
    return found


def stage_applied(store: SqlProposalStore, ops: OpsRepo, *, codes: tuple[str, ...], applied_version: str | None,
                  status: ProposalStatus = "applied", target_class: str = "HexNut") -> ProposalRecord:
    """검토 건(문서 포함)과 new_codes만 정한 제안 행 하나를 approved 또는 applied(기록 버전 applied_version)까지 둔다.
    온톨로지 버전 열람(CR-007 V13)의 제안 연결 테스트용. 정규형 제안 본문은 비워 둔다."""
    assert status in ("approved", "applied")
    review_id, doc_id = stage_review(ops)
    pid = new_ulid()
    store.request(proposal_id=pid, proposal_key=proposal_key(review_id, 1, "0.3.0", "1"), review_id=review_id,
                  doc_id=doc_id, review_round=1, base_version="0.3.0", prompt_version="1", requested_by="kim")
    assert store.transition(pid, from_={"queued"}, to="running")
    assert store.transition(pid, from_={"running"}, to="draft", draft={}, check_result={}, new_codes=list(codes),
                            target_class=target_class)
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin",
                            decided_at="2026-11-01T00:00:00+00:00", target_version="0.4.0")
    if status == "applied":
        assert store.transition(pid, from_={"approved"}, to="applied", applied_version=applied_version)
    found = store.get(pid)
    assert found is not None and found.status == status
    return found
