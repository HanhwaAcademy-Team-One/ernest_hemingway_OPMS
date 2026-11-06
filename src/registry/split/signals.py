"""분할 계획의 품질 신호(CR-012 M14). 기록만 한다. 분기·이슈에 쓰지 않는다(기준값을 문서로 보정하기 전이므로)."""

from __future__ import annotations

from collections import Counter
from typing import Any

from registry.split.model import SplitOption
from registry.split.rules import RuleContext, hits

REPLACEMENT_CHAR = chr(0xFFFD)  # 디코딩에 실패한 글자 자리


def plan_signals(ctx: RuleContext, option: SplitOption | None, *, ambiguous: bool) -> dict[str, Any]:
    """option은 신호를 낼 기준 분할안(규칙의 분할 또는 물러난 안, 없으면 None)이다."""
    blocks = ctx.layout.blocks
    chars = sum(len(b["text"]) for b in blocks)
    rows = sum(len(t.block_ids) for t in ctx.layout.tables)
    sizes = [len(c.block_ids) for c in option.candidates] if option else []
    common = option.candidates[0].common_block_ids if option else []
    return {
        **ctx.layout.extra_signals,  # csv 인코딩·구분자·머리글 반복 행
        "block_count": len(blocks),
        "kind_counts": dict(sorted(Counter(b["kind"] for b in blocks).items())),
        "longest_block": max((len(b["text"]) for b in blocks), default=0),
        "replacement_char_ratio": round(sum(b["text"].count(REPLACEMENT_CHAR) for b in blocks) / chars, 4) if chars else 0.0,
        "column_mismatch_ratio": round(sum(t.column_mismatch for t in ctx.layout.tables) / rows, 4) if rows else 0.0,
        "candidate_size_spread": max(sizes) - min(sizes) if sizes else None,
        "ambiguous": ambiguous,
        "hidden_headings": ctx.layout.hidden_headings,
        "common_property_kv_count": sum(1 for bid in common
                                        if blocks[ctx.position[bid]]["kind"] == "kv" and hits(ctx.property_terms, ctx.text_of(bid))),
    }
