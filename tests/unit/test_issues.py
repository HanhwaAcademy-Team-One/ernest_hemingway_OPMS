"""이슈 코드 등록부(kind·단계)와 make_issue(PRD 6절, DECISIONS D11)."""

from __future__ import annotations

import re

import pytest

from registry.config import PROJECT_ROOT, Settings
from registry.issues import FEEDBACK_MESSAGES, ISSUE_CODES, feedback_message, issue_kind, make_issue
from registry.lifecycle import INVALIDATION

FEEDBACK = {"invalid_decision", "link_not_found", "link_conflict", "duplicate_unresolved", "supplier_part_taken",
            "part_no_collision", "duplicate_appeared", "revalidation_failed", "ontology_changed", "price_conflict"}


def _prd_code_table() -> dict[str, tuple[set[str], str]]:
    """PRD 6절 이슈 코드표: 코드 -> (단계, 종류)."""
    text = (PROJECT_ROOT / "docs" / "PRD.md").read_text(encoding="utf-8")
    section = text.split("### 6. 이슈 모델", 1)[1].split("### 7.", 1)[0]
    rows = re.findall(r"^\| `([a-z_]+)` \| ([a-z_, ]+) \| (?:settings|온톨로지) \| (state|feedback) \|", section,
                      flags=re.MULTILINE)
    return {code: ({s.strip() for s in stages.split(",")}, kind) for code, stages, kind in rows}


def test_registry_matches_prd_code_table() -> None:
    """코드·단계·종류가 PRD 6절 표와 같다."""
    table = _prd_code_table()
    assert len(table) >= 25, "PRD 6절 표를 읽지 못함"
    assert {code: (set(entry.stages), entry.kind) for code, entry in ISSUE_CODES.items()} == table


def test_every_code_has_kind() -> None:
    assert all(entry.kind in ("state", "feedback") for entry in ISSUE_CODES.values())


def test_feedback_codes() -> None:
    assert {code for code, entry in ISSUE_CODES.items() if entry.kind == "feedback"} == FEEDBACK
    assert issue_kind("class_removed") == "state"


def test_codes_from_resume_invalidated_stages_are_feedback() -> None:
    """재개 때 비워지는 단계(직전 예약·등록 시도의 결과)에서 나오는 코드는 모두 '직전 요청이 안 된 이유'다."""
    resume = set(INVALIDATION["resume"])
    for code, entry in ISSUE_CODES.items():
        if resume & set(entry.stages):
            assert entry.kind == "feedback", code


def test_settings_levels_are_registered(settings: Settings) -> None:
    assert set(settings.issue_levels) <= set(ISSUE_CODES)


def test_make_issue_rejects_unknown_code_or_stage() -> None:
    with pytest.raises(KeyError):
        make_issue("validate", "nope", None, "x", level="error")
    with pytest.raises(ValueError):
        make_issue("reserve", "missing_required", "length", "x", level="error")


def test_make_issue_reads_settings_level() -> None:
    assert make_issue("reserve", "link_not_found", None, "x")["level"] == "error"
    with pytest.raises(KeyError):
        make_issue("validate", "missing_required", "length", "x")  # 온톨로지 등급은 level을 넘긴다


class _Any(dict):
    """템플릿 필드에 무엇이 와도 채우는 값(문장 모양만 본다)."""

    def __missing__(self, key: str) -> str:
        return "P-00000000001"


def test_every_feedback_code_has_message() -> None:
    assert {code for code, _ in FEEDBACK_MESSAGES} == FEEDBACK


@pytest.mark.parametrize("key", sorted(FEEDBACK_MESSAGES, key=str))
def test_feedback_messages_are_reviewer_sentences(key: tuple[str, str | None]) -> None:
    """화면은 message를 그대로 보인다. 이슈 코드·조치 이름 같은 개발자용 식별자가 없고 한국어 문장이다."""
    message = FEEDBACK_MESSAGES[key].format_map(_Any())
    assert re.search(r"[가-힣]", message)
    assert not re.search(r"[a-z]+_[a-z]+", message), message
    assert not any(word in message for word in ("approve", "edit", "set_class", "reject", "link_to"))


def test_feedback_message_fails_on_missing_field() -> None:
    with pytest.raises(KeyError):
        feedback_message("link_not_found")
    assert "B-99999" in feedback_message("link_not_found", part_no="B-99999")


def test_link_not_found_bad_format_message() -> None:
    """CR-001 Q14: 정확히 일치하는 품번이 없고 형식도 맞지 않을 때의 문구. 형식 예시를 함께 보인다."""
    message = feedback_message("link_not_found", "bad_format", part_no="X-1", example="P-00000000001")
    assert message == "X-1은(는) 품번 형식(P-00000000001)이 아닙니다. 연결할 품번을 다시 확인해 주세요"
    with pytest.raises(KeyError):
        feedback_message("link_not_found", "bad_format", part_no="X-1")  # 예시가 빠지면 실패


def test_every_code_has_a_short_label() -> None:
    """검토 대기 목록의 사유 칩 이름(CR-004 D14). 등록부의 모든 코드가 비지 않은 이름을 갖고 이름이 서로 다르다."""
    labels = {code: entry.label for code, entry in ISSUE_CODES.items()}
    assert len(labels) == 32 and all(label.strip() for label in labels.values()), labels
    assert len(set(labels.values())) == len(labels)
    assert labels["missing_required"] == "필수값 누락" and labels["duplicate_appeared"] == "새 중복 등장"


def test_registry_labels_match_prd_name_column() -> None:
    """등록부의 짧은 이름(IssueCode.label)이 PRD 6절 코드표의 '이름' 열과 같다(CR-004 U5)."""
    text = (PROJECT_ROOT / "docs" / "PRD.md").read_text(encoding="utf-8")
    section = text.split("### 6. 이슈 모델", 1)[1].split("### 7.", 1)[0]
    rows = re.findall(r"^\| `([a-z_]+)` \| [a-z_, ]+ \| (?:settings|온톨로지) \| (?:state|feedback) \| ([^|]+?) \|",
                      section, flags=re.MULTILINE)
    assert {code: label for code, label in rows} == {code: entry.label for code, entry in ISSUE_CODES.items()}


def test_action_labels_include_recheck() -> None:
    from registry.issues import ACTION_LABELS

    assert ACTION_LABELS["recheck"] == "중복 다시 확인"
