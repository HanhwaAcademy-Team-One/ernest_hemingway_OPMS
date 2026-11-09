"""원본 보관 키 채우기(registry migrate sources, CR-006 H39). 운영 DB source_doc.storage_key와 원본 보관소만 다룬다.

- 대상: storage_key가 null인 문서 행. 키는 doc_key(doc_id, 확장자)이고 확장자는 행의 path에서 읽는다(md·txt·xlsx·csv·pdf 밖이면 보고만)
- 판정(행의 sha256과 비교):
  - 보관소의 그 키에 파일이 이미 있으면(지금 data/uploads의 업로드 파일) 해시가 같을 때 키만 채운다(keyed). 다르면 보고만(changed)
  - 없으면 path를 찾는다(그대로 먼저, 상대 경로면 PROJECT_ROOT 기준도). 없으면 보고만(missing), 해시가 다르면 보고만(changed),
    같으면 보관소에 복사(put, 없을 때만 만든다)한 뒤 키를 채운다(copied)
- 기본은 dry run이고 아무것도 쓰지 않는다. apply면 행마다 따로 커밋한다(set_storage_key는 키가 null인 행만 바꾸는 조건부 쓰기,
  CR-008 규칙: 쓰기 잠금을 오래 쥐지 않는다). 그 사이 다른 실행이 채운 행은 건너뛴다(skipped)
- path는 바꾸지 않는다. 다시 돌리면 대상이 없다(멱등: put 멱등 + 조건부 쓰기 + storage_key 고유 인덱스)
- 이전한 옛 CLI 행 중 이미 시작한 검토 건의 retry는 체크포인트의 원래 위치(source_path)를 읽는다(State는 바꾸지 않는다).
  보관본은 내려받기·원문 보기·아직 시작하지 않은 문서의 처리 시작(A-02)에 쓰인다
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from registry.config import PROJECT_ROOT
from registry.sources.store import DOC_EXTENSIONS, SourceFileStore, SourceMissing, doc_key, sha256_stream
from registry.stores.ops_repo import OpsRepo, SourceDocRecord

Outcome = Literal["keyed", "copied", "missing", "changed", "unsupported"]


@dataclass(frozen=True)
class SourcePlan:
    """행 하나의 판정. copy_from은 copied일 때 복사할 파일."""

    outcome: Outcome
    row: dict[str, Any]
    sha256: str
    key: str | None = None
    copy_from: Path | None = None


@dataclass(frozen=True)
class SourceMigration:
    applied: bool
    keyed: list[dict[str, Any]] = field(default_factory=list)  # 보관소에 이미 있어 키만 채운(채울) 행
    copied: list[dict[str, Any]] = field(default_factory=list)  # path에서 보관소로 복사한(복사할) 행
    missing: list[dict[str, Any]] = field(default_factory=list)  # 파일을 찾지 못함(보고만)
    changed: list[dict[str, Any]] = field(default_factory=list)  # 해시가 기록과 다름(보고만)
    unsupported: list[dict[str, Any]] = field(default_factory=list)  # 확장자가 md·txt·xlsx·csv·pdf 밖(보고만)
    skipped: list[dict[str, Any]] = field(default_factory=list)  # apply 중 다른 실행이 먼저 키를 채운 행

    def as_dict(self) -> dict[str, list[dict[str, Any]]]:
        return {"keyed": self.keyed, "copied": self.copied, "missing": self.missing, "changed": self.changed,
                "unsupported": self.unsupported, "skipped": self.skipped}

    def lines(self) -> list[str]:
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: 원본 보관 키를 채울 문서 {len(self.keyed) + len(self.copied)}건"
               f"(키만 {len(self.keyed)}건, 복사 {len(self.copied)}건), 보고만: 파일 없음 {len(self.missing)}건, "
               f"해시 다름 {len(self.changed)}건, 형식 밖 {len(self.unsupported)}건"
               + (f", 다른 실행이 먼저 채워 건너뜀 {len(self.skipped)}건" if self.skipped else "")]
        for label, rows in (("키만", self.keyed), ("복사", self.copied), ("파일 없음", self.missing),
                            ("해시 다름", self.changed), ("형식 밖", self.unsupported), ("건너뜀", self.skipped)):
            out += [f"  {label} {row['doc_no']} {row['doc_id']}: {row['path']}" for row in rows]
        return out


def _row(doc: SourceDocRecord) -> dict[str, Any]:
    return {"doc_id": doc["doc_id"], "doc_no": doc["doc_no"], "path": doc["path"]}


def ext_of_path(path: str) -> str:
    """행 path의 확장자(소문자, 점 없이). 없으면 ''."""
    return Path(path).suffix[1:].lower()


def candidates(path: str, project_root: Path) -> list[Path]:
    """찾아볼 위치: 그대로 먼저, 상대 경로면 PROJECT_ROOT 기준도."""
    raw = Path(path)
    return [raw] if raw.is_absolute() else [raw, project_root / raw]


def _file_hash(path: Path) -> str:
    with path.open("rb") as fh:
        return sha256_stream(fh)[0]


def _stored_hash(store: SourceFileStore, key: str) -> str | None:
    try:
        with store.open(key) as fh:
            return sha256_stream(fh)[0]
    except SourceMissing:
        return None


def plan_row(doc: SourceDocRecord, store: SourceFileStore, project_root: Path) -> SourcePlan:
    """키가 없는 행 하나를 판정한다(읽기만)."""
    row, sha256 = _row(doc), doc["sha256"]
    ext = ext_of_path(doc["path"])
    if ext not in DOC_EXTENSIONS:
        return SourcePlan("unsupported", row, sha256)
    key = doc_key(doc["doc_id"], ext)
    stored = _stored_hash(store, key)
    if stored is not None:
        return SourcePlan("keyed" if stored == sha256 else "changed", row, sha256, key)
    found = next((p for p in candidates(doc["path"], project_root) if p.is_file()), None)
    if found is None:
        return SourcePlan("missing", row, sha256, key)
    if _file_hash(found) != sha256:
        return SourcePlan("changed", row, sha256, key)
    return SourcePlan("copied", row, sha256, key, found)


def _apply(plan: SourcePlan, ops: OpsRepo, store: SourceFileStore) -> str:
    """복사(필요하면) 뒤 키를 조건부로 채운다(행마다 따로 커밋된다). 결과: 판정 그대로, 읽은 뒤 파일이 바뀌었으면 changed,
    다른 실행이 먼저 채웠으면 skipped."""
    assert plan.key is not None
    if plan.copy_from is not None:
        data = plan.copy_from.read_bytes()
        if hashlib.sha256(data).hexdigest() != plan.sha256:  # 판정한 뒤 파일이 바뀌었다(보관하지 않는다)
            return "changed"
        store.put(plan.key, data)
    return plan.outcome if ops.set_storage_key(plan.row["doc_id"], plan.key) else "skipped"


def migrate_sources(ops: OpsRepo, store: SourceFileStore, *, apply: bool,
                    project_root: Path = PROJECT_ROOT) -> SourceMigration:
    """기본은 dry run(읽기만). apply면 keyed·copied 행마다 조건부로 쓴다(멱등)."""
    plans = [plan_row(doc, store, project_root) for doc in ops.list_source_docs() if not doc["storage_key"]]
    groups: dict[str, list[dict[str, Any]]] = {name: [] for name in ("keyed", "copied", "missing", "changed",
                                                                      "unsupported", "skipped")}
    for plan in plans:
        outcome = _apply(plan, ops, store) if apply and plan.outcome in ("keyed", "copied") else plan.outcome
        groups[outcome].append(plan.row)
    return SourceMigration(applied=apply, **groups)
