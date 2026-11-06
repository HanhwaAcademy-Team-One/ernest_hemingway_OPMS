"""분할 계획·분할안·확인 결정의 타입(CR-012 4.2절). 모두 순수 데이터다.

SplitProposal은 운영 DB(source_doc.plan_proposal, JSON)에 저장되므로 to_dict/from_dict가 결정적이고 버전에 안전하다.
저장 형식은 FORMAT_VERSION으로 구분하고, 읽을 때 모르는 키(예: 확인 뒤 서비스가 덧붙이는 decision)는 무시한다.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

SplitMethod = Literal["table_rows", "sections", "single"]
OptionMethod = Literal["table_rows", "sections"]  # single이 아닌 분할 방법
SplitUse = Literal["proposal", "alternative"]  # 확인 때 고르는 안: 규칙의 분할안 / 규칙이 물러난 안
SplitReason = Literal[
    "multiple_candidates", "multiple_part_tables", "table_and_sections", "hidden_headings",
    "no_shared_property", "class_rows_without_item_column", "unclassified_table_rows",
]  # contracts.SplitReasonCode와 같다(테스트가 get_args로 비교한다)
BlockKind = Literal["text", "kv", "table_row"]

FORMAT_VERSION = 1


def unowned_block_ids(all_block_ids: Iterable[str], owned: Iterable[Sequence[str]]) -> list[str]:
    """공통 블록: 어느 후보도 자기 블록으로 갖지 않은 블록(all_block_ids의 순서 = 원문 순서). 규칙·확인 결정·화면이 같은 계산을 쓴다."""
    taken = {block_id for ids in owned for block_id in ids}
    return [block_id for block_id in all_block_ids if block_id not in taken]


class SplitError(ValueError):
    """확인 결정을 분할 계획으로 바꿀 수 없다."""


class SplitTooFew(SplitError):
    """남은 후보가 2개 미만이다. '나누지 않기'를 골라야 한다."""


class InvalidSplitDecision(SplitError):
    """없는 후보 번호, 고를 수 없는 안, 맞지 않는 use."""


@dataclass(frozen=True)
class BlockRef:
    """확인 화면이 그릴 블록의 사본(파싱 결과에서 복사)."""

    block_id: str
    kind: BlockKind
    text: str
    sheet: str | None = None
    cell: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"block_id": self.block_id, "kind": self.kind, "text": self.text, "sheet": self.sheet, "cell": self.cell}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BlockRef:
        return cls(block_id=data["block_id"], kind=data["kind"], text=data["text"], sheet=data.get("sheet"), cell=data.get("cell"))


@dataclass(frozen=True)
class CandidatePlan:
    candidate_no: int
    block_ids: list[str]  # 자기 블록(원문 순서)
    common_block_ids: list[str]  # 함께 보여 줄 공통 블록(원문 순서)
    label: str  # 표시 이름(화면용. 키·판단에 쓰지 않는다)

    def to_dict(self) -> dict[str, Any]:
        return {"candidate_no": self.candidate_no, "block_ids": list(self.block_ids),
                "common_block_ids": list(self.common_block_ids), "label": self.label}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CandidatePlan:
        return cls(candidate_no=data["candidate_no"], block_ids=list(data["block_ids"]),
                   common_block_ids=list(data["common_block_ids"]), label=data.get("label", ""))


@dataclass(frozen=True)
class DocPlan:
    method: SplitMethod
    version: str  # 계획에 쓴 온톨로지 버전(M5)
    candidates: list[CandidatePlan]  # single이면 문서 전체인 후보 1개
    signals: dict[str, Any]  # M14. 기록만 한다


@dataclass(frozen=True)
class SplitOption:
    method: OptionMethod
    candidates: list[CandidatePlan]

    def to_dict(self) -> dict[str, Any]:
        return {"method": self.method, "candidates": [c.to_dict() for c in self.candidates]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SplitOption:
        return cls(method=data["method"], candidates=[CandidatePlan.from_dict(c) for c in data["candidates"]])


@dataclass(frozen=True)
class SplitProposal:
    version: str  # 계획에 쓴 온톨로지 버전(M5)
    recommended: SplitMethod  # 규칙의 판단(single 포함)
    split: SplitOption | None  # recommended가 single이 아니면 그 안
    alternative: SplitOption | None  # recommended가 single + ambiguous일 때 규칙이 물러난 안(있으면)
    reasons: list[SplitReason]  # 확인을 받는 이유 코드. 화면 문구는 reasons.REASON_MESSAGES(서버가 만든다)
    blocks: list[BlockRef]  # 확인 화면이 그릴 블록
    signals: dict[str, Any] = field(default_factory=dict)  # M14

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT_VERSION,
            "version": self.version,
            "recommended": self.recommended,
            "split": self.split.to_dict() if self.split else None,
            "alternative": self.alternative.to_dict() if self.alternative else None,
            "reasons": list(self.reasons),
            "blocks": [b.to_dict() for b in self.blocks],
            "signals": dict(self.signals),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SplitProposal:
        """to_dict의 역. 더 새로운 저장 형식은 거부하고, 모르는 키는 무시한다."""
        if data.get("format", FORMAT_VERSION) > FORMAT_VERSION:
            raise ValueError(f"분할안 저장 형식 {data['format']}을 읽을 수 없습니다(지원: {FORMAT_VERSION})")
        return cls(
            version=data["version"],
            recommended=data["recommended"],
            split=SplitOption.from_dict(data["split"]) if data.get("split") else None,
            alternative=SplitOption.from_dict(data["alternative"]) if data.get("alternative") else None,
            reasons=list(data.get("reasons", [])),
            blocks=[BlockRef.from_dict(b) for b in data["blocks"]],
            signals=dict(data.get("signals") or {}),
        )


@dataclass(frozen=True)
class SplitDecision:
    action: Literal["split", "no_split"]
    use: SplitUse = "proposal"
    exclude: tuple[int, ...] = ()  # 분할안(고른 안)의 후보 번호
