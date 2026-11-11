"""상세 양식 시험 도우미(KAN-130 S9). 양식이 있는 스킬마다 시험이 쓴다(docs/changes/KAN-130-S9-form.md 6절).

- check_form(result): 양식 문법을 지켰는지(블록마다 `■ 제목` 줄로 시작·블록 안에 빈 줄 없음·글머리 모양·제어 문자 없음·이모지 없음·협력사 품번 값 없음).
- assert_detail_grounded(result, question): 상세 양식에 나온 숫자·품번·날짜 토큰이 모두 그 결과의 facts·표 값·질문·헤드라인·허용 파생값에 있다(지어낸 값이 없다).
  LLM이 쓴 문장을 대조하는 서비스의 값 대조(verify.verify_answer)와 같은 함수를 쓴다.
- form_text(result, settings=None): 서비스가 조립하는 답 문장(headline + 블록들)을 그대로 만든다(링크 안내 줄 포함).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from registry.chat.answering import allowed_values, derived_values, form_answer
from registry.chat.form import CUT_NOTE, SECTION_MARK
from registry.chat.service import merge_results
from registry.chat.settings import ChatSettings, load_chat_settings
from registry.chat.skills.base import SkillResult
from registry.chat.tidy import BULLET
from registry.chat.verify import verify_answer
from registry.contracts import ChatFact, ChatTable

EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿\ufe0f]")  # 그림 문자·딩뱃·기호 보충(■ U+25A0·• U+2022는 문법 기호라 뺀다)
NUMBER = re.compile(r"\d+")


def check_form(result: SkillResult, *, supplier_part_nos: Sequence[str] = ()) -> None:
    """상세 양식 문법 검사. 결과가 양식이 없으면(detail이 비면) 실패한다."""
    assert result.detail, "양식이 없는 결과다(detail이 비었다)"
    for block in result.detail:
        lines = block.split("\n")
        assert lines[0].startswith(SECTION_MARK) and lines[0][len(SECTION_MARK):].strip(), f"블록이 `■ 제목` 줄로 시작하지 않는다: {lines[0]!r}"
        assert len(lines) >= 2, f"항목이 없는 섹션이다: {block!r}"
        assert all(line.strip() for line in lines), f"블록 안에 빈 줄이 있다: {block!r}"  # 빈 줄은 블록 사이에만 둔다
        assert not any(line.startswith(SECTION_MARK) for line in lines[1:]), f"한 블록에 제목이 둘이다: {block!r}"
        for line in lines:
            assert line == line.strip(), f"줄 앞뒤 공백: {line!r}"
            assert not any(unicodedata.category(ch).startswith("C") for ch in line), f"제어·숨김 문자: {line!r}"
            assert not EMOJI.search(line), f"이모지: {line!r}"
            if line.startswith("•"):
                assert line.startswith(BULLET) and line[len(BULLET):].strip(), f"글머리 모양이 틀렸다: {line!r}"
    text = "\n".join(result.detail)
    assert not any(no and no in text for no in supplier_part_nos), "협력사 품번 값이 양식에 있다"


def form_text(result: SkillResult, settings: ChatSettings | None = None) -> str:
    """서비스가 이 결과 하나로 조립하는 답 문장."""
    settings = settings or load_chat_settings(environ={})
    merged = merge_results([result])
    return form_answer(settings.call, merged.facts, merged.tables, merged.links, merged.headline, merged.details).text


def count_differences(facts: Sequence[ChatFact]) -> list[str]:
    """`외 N건`의 N처럼 코드가 센 값의 허용 집합: 사실 속 두 정수의 차(전체 − 보인 수)."""
    numbers = sorted({int(f.value.value) for f in facts if isinstance(f.value.value, int) and not isinstance(f.value.value, bool)})
    return [str(a - b) for a in numbers for b in numbers if a > b]


def grounded_allowed(result: SkillResult, question: str, settings: ChatSettings | None = None, extra: Sequence[str] = ()) -> list[str]:
    settings = settings or load_chat_settings(environ={})
    facts: list[ChatFact] = result.facts
    tables: list[ChatTable] = result.tables
    return [*allowed_values(question, facts, tables, result.headline), *derived_values(settings.call, facts, tables),
            *count_differences(facts), *extra]


def assert_detail_grounded(result: SkillResult, question: str = "", settings: ChatSettings | None = None, extra: Sequence[str] = ()) -> None:
    """상세 양식의 숫자·품번·날짜 토큰이 모두 그 결과의 값(facts·표·질문·헤드라인·파생 값)에 있다. 없으면 어떤 토큰인지 알린다.

    extra는 스킬이 코드로 계산해 양식에 싣는 값(건수 등)이 사실에 없을 때 시험이 이유와 함께 명시하는 허용 값이다(남용하지 않는다).
    CUT_NOTE(상한 안내)는 숫자가 없다.
    """
    text = "\n".join(b for b in result.detail if b != CUT_NOTE)
    violations = verify_answer(text, grounded_allowed(result, question, settings, extra))
    assert not violations, f"상세 양식에 근거 없는 값이 있다: {violations}"
