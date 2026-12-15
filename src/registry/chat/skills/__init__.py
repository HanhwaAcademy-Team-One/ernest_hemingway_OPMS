"""챗봇 스킬 패키지(PRD-chatbot 2·5절). build_default_registry가 스킬 26개를 등록한 등록부를 만든다.

이 함수의 이름과 시그니처는 서비스 조립(chat/factory.py)이 부른다. 바꾸지 않는다.
"""

from __future__ import annotations

from pathlib import Path

from registry.chat.guide_data import load_guide
from registry.chat.skills.activity import ReviewActivitySkill
from registry.chat.skills.guide import SiteGuideSkill
from registry.chat.skills.navigate import OpenScreenSkill
from registry.chat.skills.ontology import OntologyProposalsSkill, OntologySchemaSkill, OntologyVersionsSkill
from registry.chat.skills.ontology_relations import OntologyRelationsSkill
from registry.chat.skills.ontology_rules import OntologyRulesSkill
from registry.chat.skills.ontology_search import OntologySearchSkill
from registry.chat.skills.outcome import ReviewOutcomeSkill
from registry.chat.skills.part_insight import PartCompareSkill, PartOriginSkill
from registry.chat.skills.part_extreme import PartExtremeSkill
from registry.chat.skills.part_mates import PartMatesSkill
from registry.chat.skills.part_stats import PartStatsSkill
from registry.chat.skills.parts import ClassTreeSkill, PartDetailSkill, PartSearchSkill, PartsListSkill
from registry.chat.skills.progress import DocumentStatusSkill, DocumentsSkill, ReviewDetailSkill, ReviewQueueSkill
from registry.chat.skills.registry import SkillRegistry
from registry.chat.skills.summary import WorkSummarySkill
from registry.chat.skills.supplier_prices import SupplierPricesSkill
from registry.chat.skills.supplier_stats import SupplierStatsSkill


def build_default_registry(guide_path: Path | None = None) -> SkillRegistry:
    """기본 스킬 26개를 등록한 SkillRegistry. guide_path가 없으면 data/chat/site_guide.yaml을 읽는다.

    등록 순서가 곧 예시 질문(범위 밖·모호·인사 답이 보여 주는 것)의 순서다. 처음 묻기 좋은 것부터 앞에 둔다.
    """
    registry = SkillRegistry()
    for skill in (
        SiteGuideSkill(load_guide(guide_path)),
        ReviewQueueSkill(),
        ReviewDetailSkill(),
        ReviewOutcomeSkill(),
        ClassTreeSkill(),
        WorkSummarySkill(),
        PartSearchSkill(),
        PartDetailSkill(),
        PartsListSkill(),
        PartCompareSkill(),
        PartStatsSkill(),
        PartExtremeSkill(),
        PartMatesSkill(),
        PartOriginSkill(),
        SupplierStatsSkill(),
        SupplierPricesSkill(),
        DocumentsSkill(),
        DocumentStatusSkill(),
        ReviewActivitySkill(),
        OntologySchemaSkill(),
        OntologySearchSkill(),
        OntologyRulesSkill(),
        OntologyRelationsSkill(),
        OntologyVersionsSkill(),
        OntologyProposalsSkill(),
        OpenScreenSkill(),
    ):
        registry.register(skill)
    return registry


__all__ = ["build_default_registry"]
