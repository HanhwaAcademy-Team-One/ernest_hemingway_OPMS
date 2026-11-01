"""사람이 승인한 온톨로지 제안을 원본(ontology/)에 결정적으로 덧붙인다(CR-003 4.3·4.4절, E7·E13·E25·E26·E34·E38).

`registry ontology proposal apply`(·`revert`·`apply --revert`·`--edited`)만 부른다. 이 모듈을 import하는 곳은 cli.py뿐이다
(src/registry 전체 정적 검사, E41). 웹 API와 실행기는 어떤 경로로도 이 모듈을 올리지 않는다.
순서: 잠금 → 대상·원본 상태 확인 → 제안 검사 다시 → 계획 → 임시 복사본 검증 → 실제 쓰기·검증·원복 → 해시 재확인 →
Neo4j 현재 버전 재조회 → 운영 DB 기록. 커밋하지 않는다. 커밋 메시지를 돌려주고, 커밋·PR·머지·sync는 사람이 한다(E26).
잠금(ontology/.proposal.lock)은 작업 폴더 하나 안의 동시 실행만 막는다. 다른 작업 폴더(worktree·다른 PC)의 apply는 막지 못하고,
그 경우는 운영 DB의 조건부 전이(draft·accepted → approved)와 Neo4j 현재 버전 재조회가 막는다(U7 R2c).

쓰기 규칙(4.4절)
- YAML·CSV는 덧붙이기만 한다. 유일한 치환은 ontology.yaml의 version 한 줄이다(minor + 1, 줄 끝 보존)
- 형식 전제: UTF-8(BOM이면 거부), 파일은 줄바꿈으로 끝난다, 0열의 주석 아닌 줄은 최상위 키 한 줄뿐, 항목 들여쓰기 2칸,
  탭·`---`·`...` 없음, CSV는 첫 비주석 줄이 정해진 머리글. 어기면 아무것도 쓰지 않는다(기존 바이트는 한 바이트도 바꾸지 않는다)
- 줄 끝은 원본을 따른다(\\r\\n이 있으면 CRLF)
- 쓰기 전에 새 키가 기존 파싱 결과에 없음을 확인한다(pyyaml은 중복 키를 조용히 덮어쓴다)
- YAML 조각은 `# CR-003 제안 <proposal_id>` 주석 한 줄로 시작하고 None 필드를 뺀 dict를 safe_dump한다. CSV에는 주석 행이 없다
- 검증 셋: ① 새 바이트가 옛 바이트를 접두로 가진다(version 파일은 바뀐 줄이 하나) ② 다시 읽은 파싱 결과가 (옛 + 제안)과 같다
  ③ 컴파일 해시가 임시 복사본의 해시 H와 같다. 하나라도 어긋나면 원복한다
- 원복은 '지금 바이트 == 이번에 쓴 바이트'인 파일만 원래 바이트로 되돌린다. 다른 바이트가 된 파일(다른 프로세스·사람의 변경)은
  두고 오류 메시지에 목록을 적는다(U7 db F2)

원본 상태(4.3절 3): (a) 커밋하지 않은 변경이 없고 컴파일 해시·version이 Neo4j 현재와 같다(처음 반영) 또는 (b) 커밋하지 않은
변경이 이 제안의 대상 파일 안에만 있고, 지금 원본이 'Neo4j 현재 원본 + 이 제안의 조각'과 바이트까지 같다(파일은 썼고 운영 DB
기록만 실패한 재실행). 조각을 잘라 낸 원본이 Neo4j 현재와 같은 해시인지로 판단한다.
revert(커밋 전 취소)는 대상 파일이 모두 커밋하지 않은 변경이고 그 밖에는 변경이 없을 때만 한다. 이미 커밋했으면 git revert로
되돌린다(U7 db F1).
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from registry.config import Settings
from registry.ontology.compile import CompileError, compile_ontology, compile_source
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import Change, diff_compiled
from registry.ontology.spec import SourceError, SourceFiles, read_source
from registry.proposals.check import HANGUL, SIBLING_MARKERS, ProposalCheck, apply_draft, check_proposal
from registry.ontology.terms import normalize_term
from registry.ops_commands import PROPOSAL_MARK_SYNCED
from registry.proposals.draft import ProposalDraft, escape_target, escape_text, is_hidden
from registry.proposals.draft import new_codes as draft_new_codes
from registry.proposals.digest import content_digest
from registry.proposals.records import DecisionRecord, OntologyHistory, ProposalRecord, ProposalStatus, ProposalStore
from registry.proposals.synced import current_codes

log = logging.getLogger(__name__)

LOCK_NAME = ".proposal.lock"  # ontology/ 안. .gitignore에 있다(E38)
TMP_SUFFIX = ".cr003.tmp"
LOCK_MESSAGE = ("다른 apply가 진행 중이거나 비정상 종료로 남은 잠금입니다. 진행 중인 apply가 없음을 확인한 뒤 파일을 지우세요")
BOM = b"\xef\xbb\xbf"
ENTRY_INDENT = "  "
FRAGMENT_COMMENT = "# CR-003 제안 {proposal_id}"
VERSION_LINE = re.compile(r"^version:\s*(\d+\.\d+\.\d+)\s*$")
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
DOC_MARKER = re.compile(r"^(---|\.\.\.)(\s|$)")
MESSAGE_CHARS = 1000  # 오류 메시지에 옮기는 컴파일·검증 원문의 길이(나머지는 "..."). 형식 규칙이지 운영 임계값이 아니다
OPERATOR_MAX_CHARS = 200  # 승인자·반려자 이름의 상한(A-17 요청자 ProposalRequestIn.reviewer와 같은 형식 규칙, U7 R4)

META_FILE = "ontology.yaml"
CLASSES = ("classes.yaml", "classes")  # (파일, 최상위 키)
PROPERTIES = ("properties.yaml", "properties")
CONSTRAINTS = ("constraints.yaml", "constraints")
CONCEPTS = ("vocab/concepts.csv", ("scheme", "code", "pref_label", "broader", "selectable", "is_none"))
TERMS = ("vocab/terms.csv", ("target_type", "target_code", "text", "lang"))
CONCEPT_FLAGS = {"selectable": "true", "is_none": "false"}  # 제안 개념은 선택 가능, '없음' 아님(4.4절)
DRAFT: ProposalStatus = "draft"
APPROVED: ProposalStatus = "approved"
ACCEPTED: ProposalStatus = "accepted"  # 웹 등록 승인(CR-010). apply는 draft와 똑같이 받는다(J5)
DECLINED: ProposalStatus = "declined"  # 웹 반려. 파일을 쓰기 전에 거부한다(J2)
APPLICABLE: frozenset[ProposalStatus] = frozenset({DRAFT, ACCEPTED})  # draft·accepted → approved(4.5절)

FileKind = Literal["yaml", "csv", "version"]
ApplyMode = Literal["applied", "recorded", "unchanged", "reverted"]
Replace = Callable[[Path, Path], None]


class ApplyError(RuntimeError):
    """반영·되돌리기를 하지 않았다(또는 쓴 파일을 모두 원복했다). 메시지는 사람이 읽는 안내다."""


@dataclass(frozen=True)
class FilePlan:
    """파일 하나의 쓰기 계획. expected는 쓴 뒤 다시 읽었을 때의 파싱 결과다(검증 ②)."""

    rel: str  # ontology/ 기준 posix 경로
    kind: FileKind
    before: bytes
    after: bytes
    expected: Any


@dataclass(frozen=True)
class ApplyEnv:
    """apply·revert의 주입 묶음. current는 시작할 때 읽은 Neo4j 현재 스냅샷, current_version은 운영 DB에 기록하기 직전에
    Neo4j 현재 버전을 다시 읽는 함수(U7 R2b), changed_files는 src_dir 아래 커밋하지 않은 변경(상대 경로).
    replace는 파일 교체(테스트가 실패를 주입한다)."""

    src_dir: Path
    store: ProposalStore
    history: OntologyHistory
    current: CompiledOntology
    current_version: Callable[[], str]
    settings: Settings
    changed_files: Callable[[], set[str]]
    replace: Replace = os.replace


@dataclass(frozen=True)
class ApplyResult:
    proposal_id: str
    mode: ApplyMode
    base_version: str
    target_version: str
    files: list[str]
    new_codes: tuple[str, ...]
    changes: list[str] = field(default_factory=list)  # diff 요약(코드만)
    impacts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    commit_message: str = ""
    # 마지막 웹 판단(CR-010 J5, 이름은 본인 확인 안 됨)과 그에 대한 경고(지문이 다른 accepted, --edited로 반영한 accepted)
    web_decision: DecisionRecord | None = None
    web_warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 잠금·승인자·버전


@contextmanager
def proposal_lock(src_dir: Path) -> Iterator[Path]:
    """ontology/.proposal.lock을 O_EXCL로 만든다. 있으면 거부, 끝나면(실패 포함) 지운다(E38)."""
    path = src_dir / LOCK_NAME
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise ApplyError(f"{LOCK_MESSAGE}: {path}") from exc
    except OSError as exc:
        raise ApplyError(f"잠금 파일을 만들지 못했다({type(exc).__name__}): {path}") from exc
    try:  # 내용 쓰기가 실패해도 만든 잠금 파일은 지운다(U7 R6)
        try:
            os.write(fd, f"pid {os.getpid()} {now_iso()}\n".encode("ascii"))
        finally:
            os.close(fd)
        yield path
    finally:
        path.unlink(missing_ok=True)


def require_operator(decided_by: str | None) -> str:
    """승인자·반려자(--decided-by, 기본 OS 사용자). 앞뒤 공백을 뺀 값이 비어 있지 않고, OPERATOR_MAX_CHARS자 이하이며,
    출력 가능한 문자(str.isprintable)뿐이고 보이지 않는 문자(draft.HIDDEN_CHARS)가 없어야 한다(U5 db 보강 3, U7 R4)."""
    if not isinstance(decided_by, str) or not decided_by.strip():
        raise ApplyError("승인자(decided_by)를 알 수 없다. --decided-by로 이름을 넘긴다")
    name = decided_by.strip()
    if len(name) > OPERATOR_MAX_CHARS:
        raise ApplyError(f"승인자(decided_by)가 {len(name)}자라 상한 {OPERATOR_MAX_CHARS}자를 넘는다")
    if not name.isprintable() or any(is_hidden(ch) for ch in name):
        raise ApplyError(f"승인자(decided_by)에 출력할 수 없거나 보이지 않는 문자가 있다: {escape_text(name, None)}")
    return name


def minor_bump(version: str) -> str:
    """minor + 1, patch 0(E13)."""
    m = SEMVER.match(version)
    if m is None:
        raise ApplyError(f"version {escape_text(version)}이(가) X.Y.Z가 아니다")
    return f"{m[1]}.{int(m[2]) + 1}.0"


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 제안 → 덧붙일 항목


def _label(ko: str, en: str | None) -> dict[str, str]:
    return {"ko": ko} if en is None else {"ko": ko, "en": en}


def class_entries(draft: ProposalDraft) -> dict[str, dict[str, Any]]:
    """키 순서 parent, label, definition, key_properties, distinguishing_properties. 빈 목록·None은 쓰지 않는다
    (key_properties가 없으면 상위 계열을 물려받는다. weight None = KeyPropertySpec 기본값, E4)."""
    out: dict[str, dict[str, Any]] = {}
    for c in draft.classes:
        spec: dict[str, Any] = {"parent": c.parent, "label": _label(c.label_ko, c.label_en), "definition": c.definition}
        if c.key_properties:
            spec["key_properties"] = [kp.model_dump(exclude_none=True) for kp in c.key_properties]
        if c.distinguishing:
            spec["distinguishing_properties"] = list(c.distinguishing)
        out[c.code] = spec
    return out


def property_entries(draft: ProposalDraft) -> dict[str, dict[str, Any]]:
    """키 순서 label, datatype, canonical_unit, scheme(None은 뺀다)."""
    out: dict[str, dict[str, Any]] = {}
    for p in draft.properties:
        spec: dict[str, Any] = {"label": _label(p.label_ko, p.label_en), "datatype": p.datatype}
        if p.canonical_unit is not None:
            spec["canonical_unit"] = p.canonical_unit
        if p.scheme is not None:
            spec["scheme"] = p.scheme
        out[p.key] = spec
    return out


def constraint_entries(draft: ProposalDraft) -> dict[str, dict[str, Any]]:
    """새 클래스의 제약만(클래스는 제안 순서, 속성은 정규형 순서). 기존 클래스에는 덧붙이지 않는다."""
    classes = [c.code for c in draft.classes]
    outside = sorted({c.class_code for c in draft.constraints} - set(classes))
    if outside:
        raise ApplyError(f"제안 밖 클래스의 제약은 덧붙이지 않는다: {[escape_text(c) for c in outside]}")
    out: dict[str, dict[str, Any]] = {}
    for code in classes:
        props = {c.prop: {"required": c.required} for c in draft.constraints if c.class_code == code}
        if props:
            out[code] = props
    return out


def concept_rows(draft: ProposalDraft) -> list[dict[str, str]]:
    return [{"scheme": k.scheme, "code": k.code, "pref_label": k.pref_label, "broader": k.broader or "",
             **CONCEPT_FLAGS} for k in draft.concepts]


def term_lang(text: str) -> str:
    """한글이 있으면 ko, 아니면 en(제안 검사의 가상 적용과 같은 규칙, check.HANGUL)."""
    return "ko" if HANGUL.search(text) else "en"


def term_rows(draft: ProposalDraft) -> list[dict[str, str]]:
    return [{"target_type": "class", "target_code": c.code, "text": t, "lang": term_lang(t)}
            for c in draft.classes for t in c.terms]


def needed_files(draft: ProposalDraft) -> list[str]:
    """이 제안이 바꾸는 파일(ontology.yaml은 늘)."""
    wanted = [(CLASSES[0], bool(draft.classes)), (PROPERTIES[0], bool(draft.properties)),
              (CONSTRAINTS[0], bool(draft.constraints)), (CONCEPTS[0], bool(draft.concepts)),
              (TERMS[0], any(c.terms for c in draft.classes)), (META_FILE, True)]
    return [rel for rel, used in wanted if used]


# ---------------------------------------------------------------- 형식 전제와 파일별 계획


def _text(rel: str, data: bytes) -> str:
    if data.startswith(BOM):
        raise ApplyError(f"{rel}: UTF-8 BOM이 있어 덧붙이지 않는다(BOM 없이 저장한 뒤 다시 실행한다)")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ApplyError(f"{rel}: UTF-8이 아니다({exc.reason})") from exc


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _lines(text: str) -> list[str]:
    """줄 끝(\\n, 앞의 \\r)을 뺀 줄. splitlines는 U+2028 등에서도 쪼개므로 쓰지 않는다."""
    return [line.removesuffix("\r") for line in text.split("\n")]


def _check_terminated(rel: str, text: str) -> None:
    """형식 전제: 파일은 줄바꿈으로 끝난다(빈 파일도 거부). 기존 바이트에 줄바꿈을 더하지 않고 거부한다(U7 25 F1)."""
    if not text.endswith("\n"):
        raise ApplyError(f"{rel}: 파일이 줄바꿈으로 끝나지 않는다(형식 전제. 끝에 줄바꿈을 넣어 커밋한 뒤 다시 실행한다)")


def _check_yaml_layout(rel: str, text: str, key: str) -> None:
    top = re.compile(rf"^{re.escape(key)}:\s*(#.*)?$")
    tops: list[str] = []
    indents: list[int] = []
    for n, line in enumerate(_lines(text), 1):
        if "\t" in line:
            raise ApplyError(f"{rel}:{n}: 탭 문자가 있다(형식 전제: 탭 없음)")
        if DOC_MARKER.match(line):
            raise ApplyError(f"{rel}:{n}: 문서 구분 표시(--- 또는 ...)가 있다")
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line[0] == " ":
            indents.append(len(line) - len(line.lstrip(" ")))
        else:
            tops.append(line)
    if len(tops) != 1 or not top.match(tops[0]):
        raise ApplyError(f"{rel}: 0열의 주석 아닌 줄이 '{key}:' 한 줄이 아니다({len(tops)}줄)")
    if indents and min(indents) != len(ENTRY_INDENT):
        raise ApplyError(f"{rel}: 항목 들여쓰기가 {len(ENTRY_INDENT)}칸이 아니다({min(indents)}칸)")


def _load_yaml(rel: str, text: str) -> Any:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ApplyError(f"{rel}: YAML을 읽지 못했다({type(exc).__name__})") from exc


def _section(rel: str, text: str, key: str) -> dict[str, Any]:
    data = _load_yaml(rel, text)
    if not isinstance(data, dict) or set(data) != {key}:
        raise ApplyError(f"{rel}: 최상위 키가 '{key}' 하나가 아니다")
    section = data[key] or {}
    if not isinstance(section, dict):
        raise ApplyError(f"{rel}: '{key}'가 매핑이 아니다")
    return section


def _yaml_fragment(entries: Mapping[str, Mapping[str, Any]], proposal_id: str, eol: str) -> str:
    lines = [ENTRY_INDENT + FRAGMENT_COMMENT.format(proposal_id=proposal_id)]
    for code, spec in entries.items():
        dumped = yaml.safe_dump({code: dict(spec)}, allow_unicode=True, sort_keys=False, default_flow_style=False,
                                width=1_000_000)
        lines += [ENTRY_INDENT + line for line in dumped.split("\n") if line]
    return eol.join(lines) + eol


def _yaml_plan(rel: str, key: str, data: bytes, entries: Mapping[str, Mapping[str, Any]],
               proposal_id: str) -> FilePlan:
    text = _text(rel, data)
    _check_terminated(rel, text)
    _check_yaml_layout(rel, text, key)
    section = _section(rel, text, key)
    duplicated = sorted(set(entries) & set(section))
    if duplicated:
        raise ApplyError(f"{rel}: 이미 있는 키 {[escape_text(k) for k in duplicated]}에 덧붙이지 않는다"
                         "(pyyaml은 중복 키를 조용히 덮어쓴다)")
    eol = _eol(text)
    after = text + _yaml_fragment(entries, proposal_id, eol)
    return FilePlan(rel, "yaml", data, after.encode("utf-8"), {key: {**section, **entries}})


def csv_rows(text: str) -> list[dict[str, str]]:
    """spec._csv와 같은 읽기(#으로 시작하는 줄은 주석, 셀 앞뒤 공백 제거). 쓴 뒤에는 spec 쪽 읽기로도 다시 확인한다."""
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(io.StringIO("\n".join(lines)))]


def _csv_plan(rel: str, header: Sequence[str], data: bytes, rows: list[dict[str, str]],
              key: Callable[[Mapping[str, str]], tuple[str, ...]]) -> FilePlan:
    text = _text(rel, data)
    _check_terminated(rel, text)
    first = next((line for line in _lines(text) if line.strip() and not line.lstrip().startswith("#")), None)
    if first is None or [c.strip() for c in first.split(",")] != list(header):
        raise ApplyError(f"{rel}: 첫 비주석 줄이 머리글 {','.join(header)}이 아니다")
    old = csv_rows(text)
    existing = {key(r) for r in old}
    duplicated = sorted({key(r) for r in rows} & existing)
    if duplicated:
        raise ApplyError(f"{rel}: 이미 있는 행 {[escape_text('/'.join(k)) for k in duplicated]}을 덧붙이지 않는다")
    eol = _eol(text)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=eol)
    for row in rows:
        writer.writerow([row[c] for c in header])
    after = text + buf.getvalue()
    return FilePlan(rel, "csv", data, after.encode("utf-8"), [*old, *rows])


def _version_plan(rel: str, data: bytes, base: str, target: str) -> FilePlan:
    text = _text(rel, data)
    _check_terminated(rel, text)
    lines = text.split("\n")  # 줄 끝의 \r은 줄에 남긴다(CRLF 보존)
    found = [i for i, line in enumerate(lines) if VERSION_LINE.match(line.removesuffix("\r"))]
    if len(found) != 1:
        raise ApplyError(f"{rel}: 'version: X.Y.Z' 줄이 정확히 하나가 아니다({len(found)}줄)")
    line = lines[found[0]]
    m = VERSION_LINE.match(line.removesuffix("\r"))
    assert m is not None
    if m[1] != base:
        raise ApplyError(f"{rel}: version {m[1]}이(가) 기준 버전 {base}와 다르다")
    lines[found[0]] = line[:m.start(1)] + target + line[m.end(1):]
    meta = _load_yaml(rel, text)
    if not isinstance(meta, dict):
        raise ApplyError(f"{rel}: 매핑이 아니다")
    return FilePlan(rel, "version", data, "\n".join(lines).encode("utf-8"), {**meta, "version": target})


def build_plan(files: Mapping[str, bytes], draft: ProposalDraft, proposal_id: str, base: str,
               target: str) -> list[FilePlan]:
    """files는 needed_files(draft)의 원래 바이트. 같은 제안·같은 원본이면 같은 바이트다(결정성)."""
    plans: list[FilePlan] = []
    for (rel, key), entries in ((CLASSES, class_entries(draft)), (PROPERTIES, property_entries(draft)),
                                (CONSTRAINTS, constraint_entries(draft))):
        if entries:
            plans.append(_yaml_plan(rel, key, files[rel], entries, proposal_id))
    concepts, terms = concept_rows(draft), term_rows(draft)
    if concepts:
        plans.append(_csv_plan(CONCEPTS[0], CONCEPTS[1], files[CONCEPTS[0]], concepts, lambda r: (r["code"],)))
    if terms:
        plans.append(_csv_plan(TERMS[0], TERMS[1], files[TERMS[0]], terms,
                               lambda r: (r["target_type"], r["target_code"], r["text"])))
    plans.append(_version_plan(META_FILE, files[META_FILE], base, target))
    return plans


def strip_plan(files: Mapping[str, bytes], draft: ProposalDraft, proposal_id: str, base: str,
               target: str) -> dict[str, bytes] | None:
    """지금 원본이 '어떤 원본 + 이 제안의 조각'이면 그 원본(조각을 잘라 낸 바이트), 아니면 None.
    잘라 낸 원본으로 다시 계획한 결과가 지금 바이트와 모두 같아야 한다(조각 밖 변경이 없다는 뜻)."""
    base_files: dict[str, bytes] = {}
    try:
        for rel, data in files.items():
            text = _text(rel, data)
            if rel == META_FILE:
                base_files[rel] = _version_plan(rel, data, target, base).after
                continue
            fragment = _fragment_of(rel, draft, proposal_id, _eol(text))
            if not text.endswith(fragment):
                return None
            base_files[rel] = text[:-len(fragment)].encode("utf-8")
        planned = build_plan(base_files, draft, proposal_id, base, target)
    except ApplyError:
        return None
    return base_files if all(p.after == files[p.rel] for p in planned) else None


def _fragment_of(rel: str, draft: ProposalDraft, proposal_id: str, eol: str) -> str:
    yaml_entries = {CLASSES[0]: class_entries, PROPERTIES[0]: property_entries, CONSTRAINTS[0]: constraint_entries}
    if rel in yaml_entries:
        return _yaml_fragment(yaml_entries[rel](draft), proposal_id, eol)
    header, rows = (CONCEPTS[1], concept_rows(draft)) if rel == CONCEPTS[0] else (TERMS[1], term_rows(draft))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=eol)
    for row in rows:
        writer.writerow([row[c] for c in header])
    return buf.getvalue()


# ---------------------------------------------------------------- 파일 쓰기·검증·원복


def read_files(src_dir: Path, rels: Sequence[str]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for rel in rels:
        try:
            out[rel] = (src_dir / rel).read_bytes()
        except OSError as exc:
            raise ApplyError(f"{rel}을(를) 읽지 못했다({type(exc).__name__})") from exc
    return out


def verify_file(src_dir: Path, plan: FilePlan) -> None:
    """검증 ①·②. 디스크에서 다시 읽는다."""
    path = src_dir / plan.rel
    data = path.read_bytes()
    if data != plan.after:
        raise ApplyError(f"{plan.rel}: 쓴 바이트가 계획과 다르다")
    if plan.kind == "version":
        changed = [i for i, (a, b) in enumerate(zip(plan.before.split(b"\n"), data.split(b"\n"), strict=False))
                   if a != b]
        if len(plan.before.split(b"\n")) != len(data.split(b"\n")) or len(changed) != 1:
            raise ApplyError(f"{plan.rel}: 바뀐 줄이 하나가 아니다")
    else:
        if not data.startswith(plan.before):  # 옛 바이트는 줄바꿈으로 끝난다(형식 전제)
            raise ApplyError(f"{plan.rel}: 새 바이트가 옛 바이트를 접두로 갖지 않는다")
    text = data.decode("utf-8")
    if plan.kind == "csv":
        from registry.ontology.spec import _csv as spec_csv  # 컴파일러가 읽는 함수 그대로(4.4절 검증 ②)

        parsed: Any = spec_csv(path)
        if parsed != plan.expected or csv_rows(text) != plan.expected:
            raise ApplyError(f"{plan.rel}: 다시 읽은 행이 (기존 + 제안)과 다르다")
    elif _load_yaml(plan.rel, text) != plan.expected:
        raise ApplyError(f"{plan.rel}: 다시 읽은 파싱 결과가 (기존 + 제안)과 다르다")


def _write_all(src_dir: Path, contents: Mapping[str, bytes], replace: Replace) -> None:
    """파일마다 <파일>.cr003.tmp에 쓰고 replace한다. 남은 임시 파일은 지운다."""
    try:
        for rel, data in contents.items():
            path = src_dir / rel
            tmp = path.with_name(path.name + TMP_SUFFIX)
            tmp.write_bytes(data)
            replace(tmp, path)
    finally:
        for rel in contents:
            path = src_dir / rel
            path.with_name(path.name + TMP_SUFFIX).unlink(missing_ok=True)


def _restore(src_dir: Path, originals: Mapping[str, bytes]) -> None:
    """주어진 파일을 원래 바이트로(실제 os.replace로). 실패하면 git으로 되돌리라고 알린다."""
    try:
        _write_all(src_dir, originals, os.replace)
    except OSError as exc:
        raise ApplyError(f"원복에도 실패했다({type(exc).__name__}). git으로 {sorted(originals)}을(를) 되돌린다") from exc


def _undo(src_dir: Path, written: Mapping[str, bytes], originals: Mapping[str, bytes]) -> list[str]:
    """지금 바이트가 이번에 쓴 바이트(written) 그대로인 파일만 원래 바이트(originals)로 되돌린다(U7 db F2).
    이미 원래 바이트인 파일(쓰기 전에 실패)은 그대로 둔다. 그 밖의 바이트가 된 파일(다른 프로세스·사람이 바꿨거나 지웠다)은
    건드리지 않고 목록으로 돌려준다."""
    back: dict[str, bytes] = {}
    foreign: list[str] = []
    for rel, data in written.items():
        try:
            now = (src_dir / rel).read_bytes()
        except OSError:
            foreign.append(rel)
            continue
        if now == originals[rel]:
            continue
        if now == data:
            back[rel] = originals[rel]
        else:
            foreign.append(rel)
    _restore(src_dir, back)
    return sorted(foreign)


def _kept_note(foreign: Sequence[str]) -> str:
    """_undo가 남긴 파일의 안내(없으면 빈 문자열)."""
    if not foreign:
        return ""
    return f". 이번에 쓴 바이트가 아니어서 되돌리지 않은 파일 {list(foreign)}은(는) git으로 확인한다"


def _compile(src_dir: Path, settings: Settings, new_classes: frozenset[str] = frozenset()) -> CompiledOntology:
    try:
        return compile_ontology(src_dir, issue_levels=settings.issue_levels, new_classes=new_classes)
    except (CompileError, SourceError) as exc:
        raise ApplyError(f"원본 컴파일 실패:\n{escape_text(str(exc), MESSAGE_CHARS, keep_printable=True)}") from exc


def _source(src_dir: Path) -> SourceFiles:
    try:
        return read_source(src_dir)
    except SourceError as exc:
        raise ApplyError(f"원본을 읽지 못했다: {escape_text(str(exc), None, keep_printable=True)}") from exc


@contextmanager
def _scratch(src_dir: Path, contents: Mapping[str, bytes]) -> Iterator[Path]:
    """임시 폴더에 ontology/를 복사하고 contents를 덮어쓴다(잠금·임시 파일은 빼고)."""
    with tempfile.TemporaryDirectory(prefix="cr003-apply-") as work:
        copy = Path(work) / "ontology"
        shutil.copytree(src_dir, copy, ignore=shutil.ignore_patterns(LOCK_NAME, f"*{TMP_SUFFIX}"))
        for rel, data in contents.items():
            (copy / rel).write_bytes(data)
        yield copy


# ---------------------------------------------------------------- 판단


def _additive_problems(base: CompiledOntology, virtual: CompiledOntology) -> list[Change]:
    """제안 검사 ③과 같은 판정: added와 Class:*.sibling_markers 변경만 허용."""
    return [c for c in diff_compiled(base, virtual).changes
            if c.kind != "added" and not (c.kind == "changed" and SIBLING_MARKERS.match(c.target))]


def _summary(base: CompiledOntology, virtual: CompiledOntology) -> list[str]:
    return [f"{c.kind} {escape_target(c.target)}" for c in diff_compiled(base, virtual).changes]


def _content(record: ProposalRecord, edited: Mapping[str, Any] | None) -> ProposalDraft:
    raw = edited if edited is not None else (record.edited or record.draft)
    if raw is None:
        raise ApplyError("제안 내용(draft)이 없다")
    try:
        draft = ProposalDraft.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(escape_text(f"{'.'.join(map(str, e['loc']))}: {e['msg']}", 120, keep_printable=True)
                             for e in exc.errors()[:10])
        raise ApplyError(f"제안 내용이 정규형(ProposalDraft)이 아니다: {problems}") from exc
    overlaps = _overlaps(draft)
    if overlaps:
        raise ApplyError(f"제안 내용이 정규형(ProposalDraft)이 아니다: 겹치는 항목 {'; '.join(overlaps)}")
    return draft


def _repeated(keys: Sequence[str]) -> list[str]:
    counts = Counter(keys)
    return sorted(k for k, n in counts.items() if n > 1)


def _overlaps(draft: ProposalDraft) -> list[str]:
    """정규형은 클래스 code, 속성 key, 개념 code, 제약 (class_code, prop), 클래스별 표기(normalize_term 기준)가 겹치지 않는다
    (후처리 build_draft가 만드는 모양). 관리자 수정본(--edited)이 어기면 거부한다(U7 25 A1). 값은 escape_text를 거친다."""
    out: list[str] = []
    for what, keys in (("클래스 code", [c.code for c in draft.classes]), ("속성 key", [p.key for p in draft.properties]),
                       ("개념 code", [k.code for k in draft.concepts]),
                       ("제약 (class_code, prop)", [f"{c.class_code}.{c.prop}" for c in draft.constraints])):
        repeated = _repeated(keys)
        if repeated:
            out.append(f"{what} {[escape_text(k) for k in repeated]}")
    for c in draft.classes:
        norms = [normalize_term(t) for t in c.terms]
        repeated = _repeated(norms)
        if repeated:
            texts = sorted({t for t, n in zip(c.terms, norms, strict=True) if n in repeated})
            out.append(f"Class:{escape_text(c.code)} 표기 {[escape_text(t) for t in texts]}")
    return out


def _record(store: ProposalStore, proposal_id: str) -> ProposalRecord:
    record = store.get(proposal_id)
    if record is None:
        raise ApplyError(f"제안 {escape_text(proposal_id)}이(가) 운영 DB에 없다")
    return record


def _check_lines(items: Sequence[Any]) -> list[str]:
    return [f"{i.code} {i.target or '-'}: {escape_text(i.message, None, keep_printable=True)}" for i in items]


def _commit_message(codes: Sequence[str], proposal_id: str, base: str, target: str) -> str:
    return f"온톨로지: {', '.join(escape_target(c) for c in codes)} 추가 (제안 {proposal_id}, {base}→{target})"


@dataclass(frozen=True)
class _Prepared:
    record: ProposalRecord
    draft: ProposalDraft
    base: CompiledOntology  # 반영 전 원본의 컴파일 결과(Neo4j 현재와 같은 해시)
    base_src: SourceFiles
    target: str
    base_files: dict[str, bytes]  # 반영 전 대상 파일(처음 반영이면 지금 바이트). 원복(_undo)은 이 바이트로 되돌린다
    fresh: bool  # 4.3절 3(a)


def _prepare(env: ApplyEnv, record: ProposalRecord, draft: ProposalDraft, edited: bool) -> _Prepared:
    """원본 상태(4.3절 3)를 판정한다. (a)도 (b)도 아니면 ApplyError(아무것도 쓰지 않음).
    (b)는 커밋하지 않은 변경이 이 제안의 대상 파일 안에만 있을 때만 본다(revert와 같은 조건, U7 25 A4)."""
    current = env.current
    target = minor_bump(current.version)
    files = read_files(env.src_dir, needed_files(draft))
    for rel, data in files.items():  # BOM은 컴파일보다 먼저 본다(BOM 있는 CSV는 머리글이 깨져 컴파일 오류로만 보인다)
        _text(rel, data)
    here = _compile(env.src_dir, env.settings)
    dirty = env.changed_files() - {LOCK_NAME}
    if not dirty and here.hash == current.hash and here.version == current.version:
        return _Prepared(record, draft, here, _source(env.src_dir), target, files, fresh=True)
    outside = sorted(dirty - set(files))
    base_files = None if outside else strip_plan(files, draft, record.proposal_id, current.version, target)
    if base_files is not None:
        with _scratch(env.src_dir, base_files) as copy:
            base = _compile(copy, env.settings)
            base_src = _source(copy)
        if base.hash == current.hash and base.version == current.version and here.version == target:
            return _Prepared(record, draft, base, base_src, target, base_files, fresh=False)
    # 3(b) 재실행인데 --edited를 빠뜨렸으면 저장된 draft의 조각과 맞지 않아 여기로 온다(U7 25 사소)
    hint = ". --edited로 반영했다면 같은 수정본을 다시 넘긴다" if dirty and not outside and not edited else ""
    raise ApplyError(
        f"ontology/가 배포된 원본(Neo4j 현재 {current.version})도, 이 제안을 그 위에 적용한 결과도 아니다"
        f"(커밋하지 않은 변경 {sorted(dirty) or '없음'}, 그중 이 제안의 대상 파일 밖 {outside or '없음'}, "
        f"원본 version {here.version}). 정리한 뒤 다시 실행한다{hint}")


def _check(env: ApplyEnv, p: _Prepared) -> ProposalCheck:
    check = check_proposal(p.draft, src=p.base_src, current=p.base, history=env.history.codes_ever(),
                           settings=env.settings)
    if check.errors:
        raise ApplyError("제안 검사 오류가 있어 반영하지 않는다:\n" + "\n".join(_check_lines(check.errors)))
    return check


def _virtual(env: ApplyEnv, p: _Prepared, plans: list[FilePlan]) -> CompiledOntology:
    """임시 복사본(4.3절 6): 파일별 검증 → compile + lint(엄격 모드) → 추가만 판정. 검사의 가상 적용과 해시가 같아야 한다."""
    new_classes = frozenset(c.code for c in p.draft.classes)
    with _scratch(env.src_dir, p.base_files) as copy:
        _write_all(copy, {fp.rel: fp.after for fp in plans}, os.replace)
        for fp in plans:
            verify_file(copy, fp)
        virtual = _compile(copy, env.settings, new_classes)
    problems = _additive_problems(p.base, virtual)
    if problems:
        raise ApplyError("추가만이 아닌 변경이 생긴다: " + ", ".join(escape_target(c.target) for c in problems))
    try:
        expected = compile_source(apply_draft(p.base_src, p.draft), issue_levels=env.settings.issue_levels)
    except (CompileError, ValidationError) as exc:
        raise ApplyError("제안 검사의 가상 적용을 다시 컴파일하지 못했다(구현 오류. 쓰지 않았다)") from exc
    if expected.hash != virtual.hash:
        raise ApplyError("덧붙인 원본의 컴파일 결과가 제안 검사의 가상 적용과 다르다(구현 오류. 쓰지 않았다)")
    return virtual


def _written(plans: Sequence[FilePlan]) -> dict[str, bytes]:
    return {fp.rel: fp.after for fp in plans}


def _write_and_verify(env: ApplyEnv, p: _Prepared, plans: list[FilePlan], h: str) -> None:
    """4.3절 7. 하나라도 어긋나면 이번에 쓴 바이트 그대로인 파일을 원래 바이트로 되돌린다(_undo)."""
    try:
        _write_all(env.src_dir, _written(plans), env.replace)
        for fp in plans:
            verify_file(env.src_dir, fp)
        if _compile(env.src_dir, env.settings).hash != h:
            raise ApplyError("쓴 원본의 컴파일 해시가 임시 복사본과 다르다")
    except Exception as exc:
        foreign = _undo(env.src_dir, _written(plans), p.base_files)
        log.warning("제안 %s 반영 중 실패해 원복했다(남긴 파일 %s): %s", p.record.proposal_id, foreign, exc)
        raise ApplyError(f"원본 쓰기·검증에 실패해 이번에 쓴 파일을 원복했다{_kept_note(foreign)}: "
                         f"{escape_text(str(exc), 300, keep_printable=True)}") from exc


def _hash_now(env: ApplyEnv) -> str | None:
    """지금 원본의 컴파일 해시. 컴파일이 안 되면 None(해시 불일치로 다룬다)."""
    try:
        return _compile(env.src_dir, env.settings).hash
    except ApplyError:
        return None


def _neo4j_moved(env: ApplyEnv) -> str | None:
    """기록 직전에 Neo4j 현재 버전을 다시 읽어, 시작할 때와 다르면 그 버전(U7 R2b)."""
    now = env.current_version()
    return None if now == env.current.version else now


def _already_synced(env: ApplyEnv, record: ProposalRecord) -> bool:
    """새 코드가 모두 Neo4j 현재 스냅샷에 있다(mark-synced의 applied 판정과 같은 기준, BUG-002). 새 코드가 없으면 False."""
    return bool(record.new_codes) and set(record.new_codes) <= current_codes(env.current)


# ---------------------------------------------------------------- 진입점


def apply_proposal(env: ApplyEnv, proposal_id: str, *, decided_by: str | None,
                   edited: Mapping[str, Any] | None = None) -> ApplyResult:
    """draft·accepted를 원본에 덧붙이고 approved로 기록한다. 3(b)면 기록만, 이미 approved(같은 목표 버전)면 변화 없음.
    declined(웹 반려)는 파일을 쓰기 전에 거부한다(CR-010 J2). 마지막 웹 판단과 그 경고를 결과에 싣는다(J5)."""
    operator = require_operator(decided_by)
    with proposal_lock(env.src_dir):
        record = _record(env.store, proposal_id)
        if record.status == DECLINED:
            raise ApplyError("웹에서 반려(declined)된 제안이라 반영하지 않는다. 반영하려면 웹에서 등록 승인(accept)으로 "
                             "바꾸고, 반려를 확정하려면 `registry ontology proposal reject`")
        if record.status not in (*APPLICABLE, APPROVED):
            raise ApplyError(f"제안 상태가 {record.status}라 반영하지 않는다(draft·accepted만. approved는 기록 재실행)")
        web, web_warnings = _web_decision(env.store, record, edited is not None)
        if record.status == APPROVED and _already_synced(env, record):
            raise ApplyError(f"이 제안의 새 코드가 이미 Neo4j 현재 {env.current.version}에 있다(sync는 끝났고 applied 표시만 "
                             f"남았다. 예: --allow-dirty sync). 다시 apply하지 않는다. 반영을 커밋했으면 "
                             f"`{PROPOSAL_MARK_SYNCED}`로 표시한다(커밋 전이면 커밋 먼저)")
        draft = _content(record, edited)
        p = _prepare(env, record, draft, edited is not None)
        if record.status == APPROVED and p.fresh:
            raise ApplyError("운영 DB에는 approved인데 ontology/에 이 제안의 조각이 없다. git 기록을 확인한다")
        check = _check(env, p)
        plans = build_plan(p.base_files, draft, proposal_id, p.base.version, p.target)
        virtual = _virtual(env, p, plans)
        if p.fresh:
            _write_and_verify(env, p, plans, virtual.hash)
        mode = _record_approval(env, p, plans, virtual.hash, operator, check, edited is not None)
    codes = draft_new_codes(draft, p.base) if edited is not None else record.new_codes
    return ApplyResult(
        proposal_id=proposal_id, mode=mode, base_version=p.base.version, target_version=p.target,
        files=[fp.rel for fp in plans], new_codes=tuple(codes), changes=_summary(p.base, virtual),
        impacts=[escape_text(i, None, keep_printable=True) for i in check.impacts],
        warnings=_check_lines(check.warnings),
        commit_message=_commit_message(codes, proposal_id, p.base.version, p.target),
        web_decision=web, web_warnings=web_warnings)


def _web_decision(store: ProposalStore, record: ProposalRecord, edited: bool) -> tuple[DecisionRecord | None, list[str]]:
    """마지막 웹 판단과 경고(J5). 웹 판단은 반영 게이트가 아니다: accepted인데 판단 뒤 내용이 바뀌었거나(지문이 다름)
    --edited로 반영하면 경고만 하고 계속한다. 승인 주체는 여전히 OS 사용자 + git 작성자다(CR-003 E7)."""
    last = store.last_decisions([record.proposal_id]).get(record.proposal_id)
    if record.status != ACCEPTED or last is None:
        return last, []
    warnings: list[str] = []
    if last.content_digest != content_digest(record):
        warnings.append(f"웹 등록 승인(seq {last.seq})은 지금과 다른 내용을 보고 한 판단이다(내용 지문이 다르다)")
    if edited:
        warnings.append(f"웹 등록 승인(seq {last.seq})은 수정본(--edited)이 아니라 저장된 제안을 보고 한 판단이다")
    return last, warnings


def _record_approval(env: ApplyEnv, p: _Prepared, plans: list[FilePlan], h: str, operator: str,
                     check: ProposalCheck, edited: bool) -> ApplyMode:
    """4.3절 8. 해시와 Neo4j 현재 버전을 다시 보고 draft·accepted → approved. 전이에 지면 이 제안의 조각을 걷어 낸다(E38).
    걷어 내는 것은 지금 바이트가 조각을 붙인 바이트 그대로인 파일뿐이다(_undo). 해시·버전이 달라졌을 때는 이번 실행에서
    쓴 경우(3(a))에만 걷어 낸다(3(b)는 앞선 실행이 쓴 파일이라 그대로 둔다)."""
    record = p.record
    written = _written(plans)
    if _hash_now(env) != h:
        foreign = _undo(env.src_dir, written, p.base_files) if p.fresh else []
        raise ApplyError("운영 DB에 기록하기 직전 원본의 컴파일 해시가 달라졌다(다른 변경이 끼어들었다). 기록하지 않았다"
                         f"{_kept_note(foreign)}")
    if record.status == APPROVED:
        if record.target_version != p.target:
            raise ApplyError(f"이미 approved인데 목표 버전이 {record.target_version}이다(지금 계산 {p.target})")
        return "unchanged"
    moved = _neo4j_moved(env)
    if moved is not None:
        foreign = _undo(env.src_dir, written, p.base_files) if p.fresh else []
        raise ApplyError(f"운영 DB에 기록하기 직전 Neo4j 현재 버전이 {env.current.version}에서 {escape_text(moved)}로 "
                         f"바뀌었다(다른 곳에서 sync했다). 기록하지 않았다{_kept_note(foreign)}")
    fields: dict[str, Any] = {"decided_by": operator, "decided_at": now_iso(), "target_version": p.target}
    if edited:  # 수정본 기준으로 새 코드·목표 클래스·검사 결과를 다시 쓴다(class_suggestion이 수정본을 따른다, R2)
        fields |= {"edited": p.draft.model_dump(mode="json"), "new_codes": list(draft_new_codes(p.draft, p.base)),
                   "target_class": p.draft.target_class, "check_result": check.model_dump(mode="json")}
    if env.store.transition(record.proposal_id, from_=set(APPLICABLE), to=APPROVED, **fields):
        return "applied" if p.fresh else "recorded"
    latest = env.store.get(record.proposal_id)
    foreign = _undo(env.src_dir, written, p.base_files)
    raise ApplyError(f"운영 DB 전이(draft·accepted → approved)에 실패했다(지금 상태 {latest.status if latest else '없음'}). "
                     f"다른 프로세스가 상태를 바꿨다. 덧붙인 조각을 걷어 냈다{_kept_note(foreign)}")


def revert_proposal(env: ApplyEnv, proposal_id: str) -> ApplyResult:
    """revert(= apply --revert, 커밋 전 취소): 조각을 잘라 원래 파일로 되돌리고 approved → draft(저장소가 decided_by·
    decided_at·target_version을 비운다, U7 R1). 이 제안의 대상 파일이 모두 커밋하지 않은 변경이고 그 밖에는 커밋하지 않은
    변경이 없을 때만 한다(2R13, U7 db F1). 이미 커밋했으면 git revert로 되돌린다."""
    with proposal_lock(env.src_dir):
        record = _record(env.store, proposal_id)
        if record.status != APPROVED:
            raise ApplyError(f"제안 상태가 {record.status}라 되돌리지 않는다(approved만)")
        draft = _content(record, None)
        current = env.current
        target = minor_bump(current.version)
        if record.target_version != target:
            raise ApplyError(f"목표 버전 {record.target_version}이(가) Neo4j 현재 {current.version}에서 올린 {target}이 아니다"
                             "(이미 sync했으면 되돌리지 않는다)")
        files = read_files(env.src_dir, needed_files(draft))
        dirty = env.changed_files() - {LOCK_NAME}
        committed = sorted(set(files) - dirty)
        if committed:
            raise ApplyError(f"대상 파일 {committed}에 커밋하지 않은 변경이 없다(이미 커밋했다). 커밋한 반영은 이 명령으로 "
                             "되돌리지 않는다. git revert로 되돌린다")
        outside = sorted(dirty - set(files))
        if outside:
            raise ApplyError(f"커밋하지 않은 변경이 조각 밖에도 있다: {outside}")
        base_files = strip_plan(files, draft, proposal_id, current.version, target)
        if base_files is None:
            raise ApplyError("ontology/가 이 제안을 적용한 결과가 아니다(조각이 없거나 조각 뒤에 다른 변경이 있다)")
        with _scratch(env.src_dir, base_files) as copy:
            if _compile(copy, env.settings).hash != current.hash:
                raise ApplyError("조각을 잘라 낸 원본이 Neo4j 현재와 같지 않다")
        try:
            _write_all(env.src_dir, base_files, env.replace)
            if any((env.src_dir / rel).read_bytes() != data for rel, data in base_files.items()):
                raise ApplyError("되돌린 바이트가 계획과 다르다")
            if _compile(env.src_dir, env.settings).hash != current.hash:
                raise ApplyError("되돌린 원본의 컴파일 해시가 Neo4j 현재와 다르다")
        except Exception as exc:
            foreign = _undo(env.src_dir, base_files, files)
            raise ApplyError(f"되돌리기에 실패해 반영된 상태로 원복했다{_kept_note(foreign)}: "
                             f"{escape_text(str(exc), 300, keep_printable=True)}") from exc
        moved = _neo4j_moved(env)
        if moved is not None:
            foreign = _undo(env.src_dir, base_files, files)
            raise ApplyError(f"운영 DB에 기록하기 직전 Neo4j 현재 버전이 {current.version}에서 {escape_text(moved)}로 "
                             f"바뀌었다(다른 곳에서 sync했다). 파일을 반영된 상태로 원복했다{_kept_note(foreign)}")
        if not env.store.transition(proposal_id, from_={APPROVED}, to=DRAFT):
            foreign = _undo(env.src_dir, base_files, files)
            raise ApplyError("운영 DB 전이(approved → draft)에 실패했다(다른 프로세스가 상태를 바꿨다). "
                             f"파일을 반영된 상태로 원복했다{_kept_note(foreign)}")
        # 되돌린 대상 파일은 반영 전 바이트다. git이 아직 변경으로 보는 것(줄 끝 변환 등)은 경고에서 뺀다(U7 db F1)
        left = sorted(env.changed_files() - {LOCK_NAME} - set(base_files))
    warnings = [f"되돌린 뒤에도 커밋하지 않은 변경이 남았다: {left}"] if left else []
    return ApplyResult(proposal_id=proposal_id, mode="reverted", base_version=current.version, target_version=target,
                       files=sorted(base_files), new_codes=record.new_codes, warnings=warnings)


def git_changes(src_dir: Path) -> set[str]:
    """src_dir 아래 커밋하지 않은 변경(추적 안 하는 파일 포함, .gitignore는 뺀다). src_dir 기준 posix 상대 경로."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=src_dir, capture_output=True, text=True,
                             check=True).stdout.strip()
        out = subprocess.run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", "."],
                             cwd=src_dir, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ApplyError(f"git으로 {src_dir}의 변경을 확인하지 못했다(git 저장소 안의 원본만 반영한다)") from exc
    root, base = Path(top).resolve(), src_dir.resolve()
    paths: list[str] = []
    entries = out.decode("utf-8", "surrogateescape").split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        if entry:
            paths.append(entry[3:])
            if entry[0] in "RC" and i + 1 < len(entries):  # 이름 바꾸기·복사는 다음 항목이 원래 경로다
                i += 1
                paths.append(entries[i])
        i += 1
    out_paths: set[str] = set()
    for path in paths:
        full = (root / path).resolve()
        if full.is_relative_to(base):
            out_paths.add(full.relative_to(base).as_posix())
    return out_paths
