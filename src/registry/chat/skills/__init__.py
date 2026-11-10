"""챗봇 스킬 패키지(PRD-chatbot 2·5절). build_default_registry가 1차 스킬 12개를 등록한 등록부를 만든다.

이 함수의 이름과 시그니처는 서비스 조립(chat/factory.py)이 부른다. 바꾸지 않는다.
"""

from __future__ import annotations

from pathlib import Path

from registry.chat.guide_data import load_guide
from registry.chat.skills.guide import SiteGuideSkill
from registry.chat.skills.ontology import OntologyProposalsSkill, OntologySchemaSkill, OntologyVersionsSkill
from registry.chat.skills.parts import ClassTreeSkill, PartDetailSkill, PartSearchSkill, PartsListSkill
from registry.chat.skills.progress import DocumentStatusSkill, DocumentsSkill, ReviewDetailSkill, ReviewQueueSkill
from registry.chat.skills.registry import SkillRegistry


def build_default_registry(guide_path: Path | None = None) -> SkillRegistry:
    """기본 스킬 12개를 등록한 SkillRegistry. guide_path가 없으면 data/chat/site_guide.yaml을 읽는다."""
    registry = SkillRegistry()
    for skill in (
        SiteGuideSkill(load_guide(guide_path)),
        ClassTreeSkill(), PartsListSkill(), PartDetailSkill(), PartSearchSkill(),
        OntologySchemaSkill(), OntologyVersionsSkill(), OntologyProposalsSkill(),
        ReviewQueueSkill(), ReviewDetailSkill(), DocumentsSkill(), DocumentStatusSkill(),
    ):
        registry.register(skill)
    return registry


__all__ = ["build_default_registry"]
