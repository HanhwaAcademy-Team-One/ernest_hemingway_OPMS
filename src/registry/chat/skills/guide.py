"""site_guide 스킬(PRD-chatbot 5절): 사람이 검토한 사이트 안내(data/chat/site_guide.yaml)를 항목 id로 꺼낸다.

DB를 읽지 않는다(ChatReadSource를 쓰지 않는다). 계획 LLM은 항목 id만 고르고, 문장과 이동 버튼은 이 스킬이 정한다.
입력 모델은 안내 파일의 항목 id로 만든다: item_ids가 안내 항목 id(Literal)여야 해서 없는 id는 인자 오류(SkillArgsInvalid)가 되고
등록부가 오류 목록을 붙여 계획을 다시 묻는다. 쪽 id 단독(예 review_queue)은 <쪽>.summary로 받는다.
"""

from __future__ import annotations

from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator

from registry.chat.guide_data import GUIDE_ITEMS_MAX, GuideData
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft
from registry.chat.skills.labels import SCREEN_TITLES

SKILL_ID = "site_guide"
DESCRIPTION = (
    "사이트 사용 안내(문서 업로드·처리 현황·분할 확인·검토 대기·검토 화면·등록 부품·온톨로지 화면의 이용 방법과 자주 묻는 질문, "
    "부품 등록 전체 순서, 챗봇으로 할 수 있는 것)를 사람이 검토한 문장으로 알려 준다. "
    "item_ids에 안내 항목 id를 최대 5개 고른다. 특정 검토 건·부품·문서의 실제 값은 이 스킬이 아니라 조회 스킬로 묻는다."
)


def build_args_model(guide: GuideData) -> type[BaseModel]:
    """안내 항목 id를 enum으로 가진 입력 모델. 필드 설명에 'id: 제목' 목록이 들어가 계획 LLM이 고를 수 있다."""
    ids = guide.ids()
    listing = "; ".join(guide.catalog_lines())
    id_type = Literal[tuple(ids)]  # type: ignore[valid-type]  # 로드한 안내 id의 enum

    def _alias(cls: type[BaseModel], values: Any) -> Any:
        """쪽 id 단독 입력을 <쪽>.summary로 바꾼다. 모르는 값은 그대로 두어 검증이 거절하게 한다."""
        if not isinstance(values, list):
            return values
        return [(guide.resolve(v) or v) if isinstance(v, str) else v for v in values]

    model = create_model(
        "SiteGuideArgs",
        __config__=ConfigDict(extra="forbid"),
        __validators__={"alias_page_ids": field_validator("item_ids", mode="before")(_alias)},
        item_ids=(list[id_type], Field(min_length=1, max_length=GUIDE_ITEMS_MAX,  # type: ignore[valid-type]
                                       description=f"안내 항목 id 목록(최대 {GUIDE_ITEMS_MAX}개). 가능한 id와 제목: {listing}")),
    )
    return cast(type[BaseModel], model)


class SiteGuideSkill:
    """안내 항목을 facts로 낸다. 항목마다 출처(human_guide:<항목 id>)가 따로 붙는다."""

    def __init__(self, guide: GuideData) -> None:
        self._guide = guide
        self.spec = SkillSpec(skill_id=SKILL_ID, description=DESCRIPTION, suggestion="부품 등록은 어떻게 해?", input_schema=build_args_model(guide),
                              data_kinds=("human_guide",))

    def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        wanted: list[str] = list(dict.fromkeys(getattr(args, "item_ids")))  # 동적 모델이라 속성을 이름으로 읽는다
        draft = Draft(ctx, "human_guide", wanted[0], "사용 안내", "human_reviewed")  # item_ids는 min_length=1
        for item_id in wanted:
            item = self._guide.items[item_id]
            sid = draft.add_source("human_guide", item_id, "사용 안내", "human_reviewed")
            draft.fact(item.title, item.text, sid)
            if item.screen is not None:
                draft.link(item.screen, f"{SCREEN_TITLES[item.screen]} 화면 열기")
        return draft.finish()


__all__ = ["SKILL_ID", "SiteGuideSkill", "build_args_model"]
