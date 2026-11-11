from __future__ import annotations

import re
from pathlib import Path

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from registry.config import (
    MAX_RUNNER_WORKERS,
    PROJECT_ROOT,
    SETTINGS_PATH,
    Settings,
    load_settings,
    node_budget_seconds,
)
from registry.contracts import PAGE_MAX
from registry.normalizing import MAX_DECIMAL_PLACES
from tests.conftest import TEST_ENV


def _prd_settings_issue_codes() -> set[str]:
    """PRD 6절 이슈 코드표에서 등급 출처가 settings인 코드."""
    text = (PROJECT_ROOT / "docs" / "PRD.md").read_text(encoding="utf-8")
    section = text.split("### 6. 이슈 모델", 1)[1].split("### 7.", 1)[0]
    return set(re.findall(r"^\| `([a-z_]+)` \| [^|]+ \| settings \|", section, flags=re.MULTILINE))


def test_issue_levels_cover_prd_settings_codes(settings: Settings) -> None:
    codes = _prd_settings_issue_codes()
    assert len(codes) >= 20, "PRD 6절 표를 읽지 못함"
    assert codes <= set(settings.issue_levels), sorted(codes - set(settings.issue_levels))


def test_issue_levels_have_no_codes_outside_prd(settings: Settings) -> None:
    assert set(settings.issue_levels) <= _prd_settings_issue_codes()


def test_env_overrides_defaults_and_empty_values_are_ignored() -> None:
    s = load_settings(environ={**TEST_ENV, "REVIEW_MODE": "auto", "LLM_MODEL": ""}, dotenv_path=None)
    assert s.REVIEW_MODE == "auto"
    assert s.LLM_MODEL == "openai:gpt-6.1-terra"


def test_invalid_mode_is_rejected() -> None:
    with pytest.raises(ValidationError):
        load_settings(environ={**TEST_ENV, "REGISTER_MODE": "yolo"}, dotenv_path=None)


def test_unknown_settings_key_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "settings.yaml"
    bad.write_text(SETTINGS_PATH.read_text(encoding="utf-8").replace("top_k: 5", "top_k: 5\n  topk: 5"), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(environ=TEST_ENV, settings_path=bad, dotenv_path=None)


@pytest.mark.parametrize("value", ["0", "-5"])
def test_non_positive_request_timeout_is_rejected(tmp_path: Path, value: str) -> None:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    assert text.count("request_timeout: 60") == 1
    bad = tmp_path / "settings.yaml"
    bad.write_text(text.replace("request_timeout: 60", f"request_timeout: {value}"), encoding="utf-8")
    with pytest.raises(ValidationError, match="request_timeout"):
        load_settings(environ=TEST_ENV, settings_path=bad, dotenv_path=None)


def _with_part_no(tmp_path: Path, section: str) -> Path:
    """settings.yaml의 part_no 절(다음 최상위 키 전까지)만 section으로 바꾼 사본."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(r"^part_no:.*?(?=^\S|\Z)", lambda _: section, text, flags=re.MULTILINE | re.DOTALL)
    assert count == 1, "settings.yaml에 part_no 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def test_part_no_section_gives_current_format(settings: Settings) -> None:
    fmt = settings.part_no.to_format()
    assert (fmt.prefix, fmt.digits) == ("P-", 11)  # CR-001 Q5·Q8: 접두어 P-, 11자리
    assert fmt.format(1) == "P-00000000001"


@pytest.mark.parametrize(("prefix", "digits", "expected"), [
    ("P-", 6, "P-000001"), ("P-", 11, "P-00000000001"), ("PN-", 18, "PN-" + "0" * 17 + "1"), ("P", 6, "P000001"),
])
def test_valid_part_no_section_is_accepted(tmp_path: Path, prefix: str, digits: int, expected: str) -> None:
    path = _with_part_no(tmp_path, f'part_no:\n  prefix: "{prefix}"\n  digits: {digits}\n')
    s = load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)
    assert s.part_no.to_format().format(1) == expected


@pytest.mark.parametrize("prefix", ["", "p-", "P1", "-P", "P_", "Ｐ-", "P -"])
def test_bad_part_no_prefix_is_rejected(tmp_path: Path, prefix: str) -> None:
    path = _with_part_no(tmp_path, f'part_no:\n  prefix: "{prefix}"\n  digits: 6\n')
    with pytest.raises(ValidationError, match="prefix"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("digits", ["5", "19", "0", "-1", "6.5", '"6"', "true"])
def test_part_no_digits_out_of_range_is_rejected(tmp_path: Path, digits: str) -> None:
    path = _with_part_no(tmp_path, f'part_no:\n  prefix: "P-"\n  digits: {digits}\n')
    with pytest.raises(ValidationError, match="digits"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("section", [
    'part_no:\n  prefix: "P-"\n  digits: 6\n  check: luhn\n',  # 체크 디짓 필드는 두지 않는다(D-d)
    'part_no:\n  prefix: "P-"\n',
    'part_no:\n  digits: 6\n',
    "",  # 절 자체가 없음
])
def test_part_no_section_rejects_unknown_or_missing_keys(tmp_path: Path, section: str) -> None:
    path = _with_part_no(tmp_path, section)
    with pytest.raises(ValidationError, match="part_no"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_part_no_section_is_immutable(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.part_no.digits = 11  # type: ignore[misc]


def _with_reconcile(tmp_path: Path, section: str) -> Path:
    """settings.yaml의 reconcile 절(다음 최상위 키 전까지)만 section으로 바꾼 사본."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(r"^reconcile:.*?(?=^\S|\Z)", lambda _: section, text, flags=re.MULTILINE | re.DOTALL)
    assert count == 1, "settings.yaml에 reconcile 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def test_reconcile_section(settings: Settings) -> None:
    assert settings.reconcile.stale_reservation_days == 30  # CR-001 D-i


def test_valid_reconcile_section_is_accepted(tmp_path: Path) -> None:
    path = _with_reconcile(tmp_path, "reconcile:\n  stale_reservation_days: 1\n")
    assert load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).reconcile.stale_reservation_days == 1


@pytest.mark.parametrize("days", ["0", "-1", "1.5", '"30"', "true", "null"])
def test_bad_stale_reservation_days_is_rejected(tmp_path: Path, days: str) -> None:
    path = _with_reconcile(tmp_path, f"reconcile:\n  stale_reservation_days: {days}\n")
    with pytest.raises(ValidationError, match="stale_reservation_days"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("section", [
    "reconcile:\n  stale_reservation_days: 30\n  auto_void: true\n",  # 방치 예약을 자동 만료하지 않는다(Q9)
    "reconcile: {}\n",
    "",  # 절 자체가 없음
])
def test_reconcile_section_rejects_unknown_or_missing_keys(tmp_path: Path, section: str) -> None:
    path = _with_reconcile(tmp_path, section)
    with pytest.raises(ValidationError, match="reconcile"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


# ---- ontology_proposal 절(CR-003 E11·E35)

PROPOSAL_SECTION = {  # 설계서 3절 #storage의 처음 값
    "max_calls": 2, "max_blocks": 200, "max_chars": 20000, "max_new_classes": 3, "max_new_properties": 8,
    "max_new_concepts": 12, "max_terms_per_target": 5, "max_label_length": 40, "max_definition_length": 200,
    "max_reason_length": 500, "min_quote_chars": 4, "max_quote_chars": 300, "max_llm_output_bytes": 65536,
    "auto_request": True,  # KAN-88(D26, 승인된 사양 변경으로 더한 키. 11/05 리뷰 뒤 꺼짐 → KAN-88 후속에서 켜짐)
}


def _with_proposal(tmp_path: Path, section: str) -> Path:
    """settings.yaml의 ontology_proposal 절(다음 최상위 키 전까지)만 section으로 바꾼 사본."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(r"^ontology_proposal:.*?(?=^\S|\Z)", lambda _: section, text,
                              flags=re.MULTILINE | re.DOTALL)
    assert count == 1, "settings.yaml에 ontology_proposal 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def _proposal_yaml(**changes: object) -> str:
    values = {**PROPOSAL_SECTION, **changes}
    return "ontology_proposal:\n" + "".join(f"  {k}: {v}\n" for k, v in values.items())


def test_ontology_proposal_section_has_design_values(settings: Settings) -> None:
    assert settings.ontology_proposal.model_dump() == PROPOSAL_SECTION


def test_valid_ontology_proposal_section_is_accepted(tmp_path: Path) -> None:
    path = _with_proposal(tmp_path, _proposal_yaml(max_calls=1, min_quote_chars=300))
    loaded = load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).ontology_proposal
    assert (loaded.max_calls, loaded.min_quote_chars) == (1, 300)


@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"2"', "true", "null"])
def test_bad_ontology_proposal_limit_is_rejected(tmp_path: Path, value: str) -> None:
    path = _with_proposal(tmp_path, _proposal_yaml(max_calls=value))
    with pytest.raises(ValidationError, match="max_calls"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("value", ['"true"', "1", "null"])
def test_auto_request_must_be_bool(tmp_path: Path, value: str) -> None:
    path = _with_proposal(tmp_path, _proposal_yaml(auto_request=value))
    with pytest.raises(ValidationError, match="auto_request"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize(("value", "expected"), [("true", True), ("false", False)])
def test_auto_request_can_be_turned_on_and_off(tmp_path: Path, value: str, expected: bool) -> None:
    path = _with_proposal(tmp_path, _proposal_yaml(auto_request=value))
    assert load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).ontology_proposal.auto_request is expected


def test_min_quote_chars_above_max_is_rejected(tmp_path: Path) -> None:
    path = _with_proposal(tmp_path, _proposal_yaml(min_quote_chars=301))
    with pytest.raises(ValidationError, match="min_quote_chars"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("section", [
    _proposal_yaml(default_key_weight=1.0),  # 가중치 기본값은 KeyPropertySpec 한 곳(1R2)
    "ontology_proposal:\n  max_calls: 2\n",  # 키가 빠짐
    "",  # 절 자체가 없음
])
def test_ontology_proposal_section_rejects_unknown_or_missing_keys(tmp_path: Path, section: str) -> None:
    path = _with_proposal(tmp_path, section)
    with pytest.raises(ValidationError, match="ontology_proposal"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_ontology_proposal_section_is_immutable(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.ontology_proposal.max_calls = 5  # type: ignore[misc]


@pytest.mark.parametrize(("places", "ok"), [(0, True), (MAX_DECIMAL_PLACES, True), (MAX_DECIMAL_PLACES + 1, False)])
def test_decimal_places_must_fit_rounding_precision(tmp_path: Path, places: int, ok: bool) -> None:
    """BUG-003: 정수부 상한 + decimal_places가 normalizing.ROUND_CONTEXT 정밀도 안에 들어야 한다."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    assert text.count("decimal_places: 2") == 1
    path = tmp_path / "settings.yaml"
    path.write_text(text.replace("decimal_places: 2", f"decimal_places: {places}"), encoding="utf-8")
    if ok:
        assert load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).normalize.decimal_places == places
    else:
        with pytest.raises(ValidationError, match="decimal_places"):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


# ---- ontology_versions 절(CR-007 V6·V11·V17·V24)

VERSIONS_SECTION = {  # 설계서 4.4절의 처음 값
    "snapshot_cache_size": 4, "snapshot_failure_ttl_seconds": 30.0, "snapshot_wait_seconds": 10.0,
    "default_page_size": 20, "max_page_size": 100, "max_diff_changes": 2000, "diff_cache_size": 8,
    "max_concurrent_diffs": 2, "diff_wait_seconds": 10.0,
}
VERSIONS_INT_KEYS = ("snapshot_cache_size", "default_page_size", "max_page_size", "max_diff_changes", "diff_cache_size",
                     "max_concurrent_diffs")
VERSIONS_FLOAT_KEYS = ("snapshot_failure_ttl_seconds", "snapshot_wait_seconds", "diff_wait_seconds")


def _with_versions(tmp_path: Path, section: str) -> Path:
    """settings.yaml의 ontology_versions 절(다음 최상위 키 전까지)만 section으로 바꾼 사본."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(r"^ontology_versions:.*?(?=^\S|\Z)", lambda _: section, text,
                              flags=re.MULTILINE | re.DOTALL)
    assert count == 1, "settings.yaml에 ontology_versions 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def _versions_yaml(**changes: object) -> str:
    values = {**VERSIONS_SECTION, **changes}
    return "ontology_versions:\n" + "".join(f"  {k}: {v}\n" for k, v in values.items())


def test_ontology_versions_section_has_design_values(settings: Settings) -> None:
    assert settings.ontology_versions.model_dump() == VERSIONS_SECTION


def test_valid_ontology_versions_section_is_accepted(tmp_path: Path) -> None:
    path = _with_versions(tmp_path, _versions_yaml(default_page_size=100, snapshot_wait_seconds=0.5))
    loaded = load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).ontology_versions
    assert (loaded.default_page_size, loaded.snapshot_wait_seconds) == (100, 0.5)


@pytest.mark.parametrize("key", VERSIONS_INT_KEYS)
@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"2"', "true", "null"])
def test_bad_ontology_versions_int_is_rejected(tmp_path: Path, key: str, value: str) -> None:
    path = _with_versions(tmp_path, _versions_yaml(**{key: value}))
    with pytest.raises(ValidationError, match=key):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("key", VERSIONS_FLOAT_KEYS)
@pytest.mark.parametrize("value", ["0", "-1", "-0.5", '"soon"', "null"])
def test_bad_ontology_versions_seconds_is_rejected(tmp_path: Path, key: str, value: str) -> None:
    path = _with_versions(tmp_path, _versions_yaml(**{key: value}))
    with pytest.raises(ValidationError, match=key):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_default_page_size_above_max_is_rejected(tmp_path: Path) -> None:
    path = _with_versions(tmp_path, _versions_yaml(default_page_size=101))
    with pytest.raises(ValidationError, match="default_page_size"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("section", [
    _versions_yaml(max_snapshot_bytes=1000),  # 모르는 키
    "ontology_versions:\n  snapshot_cache_size: 4\n",  # 키가 빠짐
    "",  # 절 자체가 없음
])
def test_ontology_versions_section_rejects_unknown_or_missing_keys(tmp_path: Path, section: str) -> None:
    path = _with_versions(tmp_path, section)
    with pytest.raises(ValidationError, match="ontology_versions"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_ontology_versions_section_is_immutable(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.ontology_versions.max_diff_changes = 5  # type: ignore[misc]


# ---- part_search 절(CR-005 4.4절, PS22)

SEARCH_SECTION = {  # 설계서 4.4절의 처음 값
    "max_criteria": 12, "page_size": 20, "max_page_size": 100, "max_scan": 5000, "max_blocking_keys": 50,
    "similar_min_score": 0.5, "non_key_weight": 0.5, "round_digits": 4,
    "max_concurrent": 4, "query_timeout_seconds": 10,  # B2-FIX-B에서 더한 두 키(동시 검색 수, 후보 읽기 시한)
}


def _with_search(tmp_path: Path, section: str) -> Path:
    """settings.yaml의 part_search 절(다음 최상위 키 전까지)만 section으로 바꾼 사본."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(r"^part_search:.*?(?=^\S|\Z)", lambda _: section, text, flags=re.MULTILINE | re.DOTALL)
    assert count == 1, "settings.yaml에 part_search 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def _search_yaml(**changes: object) -> str:
    values = {**SEARCH_SECTION, **changes}
    return "part_search:\n" + "".join(f"  {k}: {v}\n" for k, v in values.items())


def test_part_search_section_has_design_values(settings: Settings) -> None:
    assert settings.part_search.model_dump() == SEARCH_SECTION


def test_valid_part_search_section_is_accepted(tmp_path: Path) -> None:
    path = _with_search(tmp_path, _search_yaml(max_criteria=64, page_size=1000, max_page_size=1000, max_blocking_keys=0,
                                               similar_min_score=1, round_digits=0))
    loaded = load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).part_search
    assert (loaded.max_criteria, loaded.max_page_size, loaded.max_blocking_keys) == (64, 1000, 0)


@pytest.mark.parametrize(("key", "value"), [
    ("page_size", 101),  # max_page_size보다 크다
    ("max_page_size", 1001),  # 계약 경계 SEARCH_SCHEMA_MAX_PAGE_SIZE 초과
    ("max_criteria", 65),  # 계약 경계 SEARCH_SCHEMA_MAX_CRITERIA 초과
    ("max_criteria", 0), ("page_size", 0), ("max_scan", 0), ("max_blocking_keys", -1), ("round_digits", -1),
    ("similar_min_score", 0), ("similar_min_score", 1.5), ("non_key_weight", 0), ("max_scan", '"5000"'),
    ("max_concurrent", 0), ("max_concurrent", '"4"'), ("query_timeout_seconds", 0),  # B2-FIX-B
])
def test_bad_part_search_value_is_rejected(tmp_path: Path, key: str, value: object) -> None:
    path = _with_search(tmp_path, _search_yaml(**{key: value}))
    with pytest.raises(ValidationError, match=key):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("section", [_search_yaml(max_scan_rows=1), "part_search:\n  max_criteria: 12\n", ""])
def test_part_search_section_rejects_unknown_or_missing_keys(tmp_path: Path, section: str) -> None:
    path = _with_search(tmp_path, section)
    with pytest.raises(ValidationError, match="part_search"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize(("length", "ok"), [(64, True), (256, True), (257, False)])
def test_max_value_length_must_fit_search_schema_bound(tmp_path: Path, length: int, ok: bool) -> None:
    """PS22: normalize.max_value_length ≤ contracts.SEARCH_SCHEMA_MAX_TEXT(요청 스키마 경계)."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    assert text.count("max_value_length: 64") == 1
    path = tmp_path / "settings.yaml"
    path.write_text(text.replace("max_value_length: 64", f"max_value_length: {length}"), encoding="utf-8")
    if ok:
        assert load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).normalize.max_value_length == length
    else:
        with pytest.raises(ValidationError, match="max_value_length"):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_empty_settings_file_is_rejected(tmp_path: Path) -> None:
    empty = tmp_path / "settings.yaml"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(environ=TEST_ENV, settings_path=empty, dotenv_path=None)


def test_settings_are_immutable(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.REVIEW_MODE = "auto"  # type: ignore[misc]


def test_secrets_are_not_printed(settings: Settings) -> None:
    assert "main-secret-pw" not in repr(settings)
    assert "main-secret-pw" not in str(settings.neo4j_conn("main"))


def test_neo4j_conn_targets(settings: Settings) -> None:
    main = settings.neo4j_conn("main")
    ev = settings.neo4j_conn("eval")
    assert (main.uri, main.password.get_secret_value()) == ("bolt://localhost:7687", "main-secret-pw")
    assert (ev.uri, ev.password.get_secret_value()) == ("bolt://localhost:7688", "eval-secret-pw")


def test_studio_env_uses_separate_stores_and_dry_run() -> None:
    """langgraph dev는 .env.studio를 먼저 올린다. 그 위에 .env 값이 빈 곳만 채운다."""
    studio = {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env.studio").items() if v is not None}
    s = load_settings(environ={**TEST_ENV, "DATABASE_URL": "sqlite:///data/ops.sqlite", **studio}, dotenv_path=None)
    assert s.REGISTER_MODE == "dry_run"
    assert s.DATABASE_URL != "sqlite:///data/ops.sqlite"
    conn = s.neo4j_conn("main")
    assert conn.uri == s.NEO4J_EVAL_URI
    assert conn.password.get_secret_value() == "eval-secret-pw"


# ---------------------------------------------------------------- 원본 보관·묶음 업로드·본문 상한(CR-006 4.6절)


def _with_text(tmp_path: Path, old: str, new: str) -> Path:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path = tmp_path / "settings.yaml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


def test_cr006_settings_have_design_values(settings: Settings) -> None:
    upload, api = settings.upload, settings.api
    assert (upload.max_name_chars, upload.max_zip_entries) == (255, 500)
    assert upload.batch.model_dump() == {"max_archive_bytes": 20_000_000, "max_members": 50,
                                         "max_unpacked_bytes": 50_000_000, "max_path_chars": 1024, "max_concurrent": 2}
    assert api.max_concurrent_downloads == 4 and api.body_limit.default_bytes == 1_048_576
    assert [(r.method, r.path, r.max_bytes) for r in api.body_limit.routes] == [
        ("POST", "/api/v1/documents", 6_000_000), ("POST", "/api/v1/upload-batches", 52_000_000),
        ("POST", "/api/v1/parts/search", 393_216),  # CR-005 U6: 검색 JSON 행
        ("POST", "/api/v1/fit/judge", 73_728), ("POST", "/api/v1/fit/judge-batch", 7_000_000),  # A-42·A-43 적합성 판정 JSON 행
        ("POST", "/api/v1/chat/ask", 32_768),  # KAN-110: 챗봇 질문 JSON 행
        ("POST", "/api/auth/login", 4_096)]  # KAN-124: 로그인 JSON 행(보안 점검 11/10)


def test_members_above_zip_entries_is_rejected(tmp_path: Path) -> None:
    path = _with_text(tmp_path, "    max_members: 50 ", "    max_members: 501 ")
    with pytest.raises(ValidationError, match="max_members"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_max_merged_cells_has_design_value(settings: Settings) -> None:
    assert settings.upload.max_merged_cells == 250_000  # KAN-77·KAN-79: 파일 전체 합계 25만 칸


@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"250000"'])
def test_bad_max_merged_cells_is_rejected(tmp_path: Path, value: str) -> None:
    path = _with_text(tmp_path, "  max_merged_cells: 250000 ", f"  max_merged_cells: {value} ")
    with pytest.raises(ValidationError, match="max_merged_cells"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("value", ["0", "1001", "1.5", '"500"'])
def test_bad_max_zip_entries_is_rejected(tmp_path: Path, value: str) -> None:
    path = _with_text(tmp_path, "  max_zip_entries: 500 ", f"  max_zip_entries: {value} ")
    with pytest.raises(ValidationError, match="max_zip_entries"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("old, new", [
    ("{method: POST, path: /api/v1/documents,", "{method: HEAD, path: /api/v1/documents,"),
    ("{method: POST, path: /api/v1/documents,", "{method: POST, path: api/v1/documents,"),
    ("{method: POST, path: /api/v1/documents,", "{method: POST, path: /api/v1/doc uments,"),
    ("{method: POST, path: /api/v1/documents, max_bytes: 6000000}", "{method: POST, path: /api/v1/documents, max_bytes: 0}"),
    ("    default_bytes: 1048576 ", "    default_bytes: -1 "),
])
def test_bad_body_limit_rows_are_rejected(tmp_path: Path, old: str, new: str) -> None:
    path = _with_text(tmp_path, old, new)
    with pytest.raises(ValidationError, match="body_limit"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_source_store_dir_relative_and_absolute() -> None:
    assert load_settings(environ=TEST_ENV, dotenv_path=None).source_store_dir() == PROJECT_ROOT / "data" / "uploads"
    rel = load_settings(environ={**TEST_ENV, "SOURCE_STORE_DIR": "data/other"}, dotenv_path=None)
    assert rel.source_store_dir() == PROJECT_ROOT / "data" / "other"
    absolute = Path(PROJECT_ROOT.anchor) / "registry" / "sources"  # Windows면 'D:\registry\sources' 같은 드라이브 문자 경로
    s = load_settings(environ={**TEST_ENV, "SOURCE_STORE_DIR": str(absolute)}, dotenv_path=None)
    assert s.source_store_dir() == absolute


DEFAULT_WORKERS_LINE = "runner_workers: 2\n"  # settings.yaml의 기본값 줄(CR-008 P23)


@pytest.mark.parametrize("value", ["0", "5", '"2"'])
def test_runner_workers_out_of_range_or_string_is_rejected(tmp_path: Path, value: str) -> None:
    """api.runner_workers는 1~4 정수(CR-008 P2, 스키마 경계 MAX_RUNNER_WORKERS). 문자열은 받지 않는다(strict)."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    assert text.count(DEFAULT_WORKERS_LINE) == 1
    bad = tmp_path / "settings.yaml"
    bad.write_text(text.replace(DEFAULT_WORKERS_LINE, f"runner_workers: {value}\n"), encoding="utf-8")
    with pytest.raises(ValidationError, match="runner_workers"):
        load_settings(environ=TEST_ENV, settings_path=bad, dotenv_path=None)


@pytest.mark.parametrize("value", [1, 2, 3, MAX_RUNNER_WORKERS])
def test_runner_workers_in_range_is_accepted(tmp_path: Path, value: int) -> None:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    good = tmp_path / "settings.yaml"
    assert text.count(DEFAULT_WORKERS_LINE) == 1
    good.write_text(text.replace(DEFAULT_WORKERS_LINE, f"runner_workers: {value}\n"), encoding="utf-8")
    assert load_settings(environ=TEST_ENV, settings_path=good, dotenv_path=None).api.runner_workers == value


def test_default_runner_workers_is_two(settings: Settings) -> None:
    """CR-008 U5의 load 확인(tests/load, 작업 스레드 2·4)을 통과해 2로 올렸다(P23). 4는 실제 모델 측정 뒤다."""
    assert settings.api.runner_workers == 2 and MAX_RUNNER_WORKERS == 4


def test_review_queue_section(settings: Settings, tmp_path: Path) -> None:
    """CR-004 D9: '재확인 필요'에 보일 새 품번 수. 0 이하·모르는 키는 거부한다."""
    assert settings.review_queue.recheck_part_nos_max == 5
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    for bad in ("recheck_part_nos_max: 0", "recheck_part_nos_max: 5\n  extra: 1"):
        path = tmp_path / "settings.yaml"
        path.write_text(text.replace("recheck_part_nos_max: 5", bad, 1), encoding="utf-8")
        with pytest.raises(ValidationError, match="review_queue"):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


# ---------------------------------------------------------------- 요청 출처 검사(BUG-006)


def test_bug006_request_guard_values(settings: Settings) -> None:
    guard = settings.api.request_guard
    assert guard.allowed_hosts == ("127.0.0.1", "localhost")
    assert guard.allowed_origins == ("http://localhost:5173", "http://127.0.0.1:5173")


def test_deployed_settings_have_no_dotless_test_host() -> None:
    """검토 25 D1: 배포 settings.yaml에 TestClient 기본 Host(testserver)나 점 없는 이름을 두지 않는다(LLMNR·NBT-NS rebinding).
    localhost는 브라우저·OS가 루프백으로만 푸는 특수 이름이라 예외다. 테스트는 tests/conftest.py 픽스처가 testserver를 더한다."""
    hosts = load_settings(environ={}, dotenv_path=None).api.request_guard.allowed_hosts
    assert "testserver" not in hosts
    assert [h for h in hosts if "." not in h and not h.startswith("[") and h != "localhost"] == []


@pytest.mark.parametrize("old, new", [
    ('allowed_hosts: ["127.0.0.1", "localhost"]', "allowed_hosts: []"),
    ('allowed_hosts: ["127.0.0.1", "localhost"]', 'allowed_hosts: ["*"]'),
    ('allowed_hosts: ["127.0.0.1", "localhost"]', 'allowed_hosts: ["localhost:8000"]'),
    ('allowed_origins: ["http://localhost:5173", "http://127.0.0.1:5173"]', 'allowed_origins: ["null"]'),
    ('allowed_origins: ["http://localhost:5173", "http://127.0.0.1:5173"]', 'allowed_origins: ["http://localhost:5173/"]'),
])
def test_bad_request_guard_is_rejected(tmp_path: Path, old: str, new: str) -> None:
    path = _with_text(tmp_path, old, new)
    with pytest.raises(ValidationError, match="request_guard"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


# ---------------------------------------------------------------- PostgreSQL·영속 작업 큐(CR-009 4.4절, G3·G24)

POSTGRES_SECTION = {  # 설계서 4.4절의 처음 값
    "pool_size": 5, "max_overflow": 10, "pool_timeout_seconds": 10, "cli_pool_size": 2, "checkpointer_pool_size": 2,
    "lock_timeout_ms": 5000, "statement_timeout_ms": 30000, "idle_in_transaction_timeout_ms": 60000,
}
JOB_SECTION = {"lease_seconds": 300, "safety_seconds": 60, "heartbeat_seconds": 15, "poll_seconds": 15, "max_attempts": 3}


def _with_section(tmp_path: Path, name: str, values: dict[str, object]) -> Path:
    """settings.yaml의 name 절(다음 최상위 키 전까지)만 values로 바꾼 사본."""
    section = f"{name}:\n" + "".join(f"  {k}: {v}\n" for k, v in values.items())
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(rf"^{name}:.*?(?=^\S|\Z)", lambda _: section, text, flags=re.MULTILINE | re.DOTALL)
    assert count == 1, f"settings.yaml에 {name} 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def test_postgres_and_job_sections_have_design_values(settings: Settings) -> None:
    assert settings.postgres.model_dump() == POSTGRES_SECTION
    assert settings.job.model_dump() == JOB_SECTION


@pytest.mark.parametrize(("name", "base"), [("postgres", POSTGRES_SECTION), ("job", JOB_SECTION)])
@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"5"', "true", "null"])
def test_bad_postgres_or_job_value_is_rejected(tmp_path: Path, name: str, base: dict[str, int], value: str) -> None:
    """모두 0보다 큰 정수(strict). 키마다 같은 규칙이다."""
    for key in base:
        path = _with_section(tmp_path, name, {**base, key: value})
        with pytest.raises(ValidationError, match=key):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize(("name", "base"), [("postgres", POSTGRES_SECTION), ("job", JOB_SECTION)])
def test_postgres_or_job_section_rejects_unknown_or_missing_keys(tmp_path: Path, name: str,
                                                                 base: dict[str, int]) -> None:
    first = next(iter(base))
    for values in ({**base, "extra": 1}, {k: v for k, v in base.items() if k != first}):
        path = _with_section(tmp_path, name, values)
        with pytest.raises(ValidationError, match=name):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_node_budget_is_llm_timeout_times_attempts_plus_waits(settings: Settings) -> None:
    """G24 ④: 60 × 3 + (1 + 2) = 183초(지금 settings.yaml)."""
    assert node_budget_seconds(settings) == 183
    changed = settings.model_copy(update={"retry": settings.retry.model_copy(update={"max_attempts": 1})})
    assert node_budget_seconds(changed) == 60  # 시도 하나면 대기가 없다


def _lease_floor(settings: Settings) -> int:
    floor = node_budget_seconds(settings) + settings.job.safety_seconds + 2 * settings.job.heartbeat_seconds
    assert floor == int(floor)
    return int(floor)


def test_default_lease_exceeds_floor(settings: Settings) -> None:
    assert _lease_floor(settings) == 273 < settings.job.lease_seconds == 300


@pytest.mark.parametrize(("delta", "ok"), [(0, False), (1, True), (-1, False)])
def test_lease_must_exceed_node_budget_safety_and_two_heartbeats(tmp_path: Path, settings: Settings,
                                                                 delta: int, ok: bool) -> None:
    """G24 ⑤ 경계: lease = node_budget + safety + 2 × heartbeat면 거부, 1 크면 통과."""
    path = _with_section(tmp_path, "job", {**JOB_SECTION, "lease_seconds": _lease_floor(settings) + delta})
    if ok:
        assert load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).job.lease_seconds == 274
    else:
        with pytest.raises(ValidationError, match="lease_seconds"):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_lease_validator_follows_llm_timeout(tmp_path: Path) -> None:
    """llm.request_timeout을 올리면 임대 검증기가 다시 계산한다(7.3절: 그 값을 바꾸는 CR은 lease_seconds를 함께 본다)."""
    path = _with_text(tmp_path, "request_timeout: 60", "request_timeout: 80")  # 80 × 3 + 3 + 60 + 30 = 333 ≥ 300
    with pytest.raises(ValidationError, match="lease_seconds"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("field", ["DATABASE_URL", "EVAL_DATABASE_URL"])
@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///data/ops.sqlite",
                                 "postgresql+psycopg://registry:pw@127.0.0.1:5432/registry"])
def test_database_url_dialects_accepted(field: str, url: str) -> None:
    s = load_settings(environ={**TEST_ENV, field: url}, dotenv_path=None)
    assert getattr(s, field) == url


@pytest.mark.parametrize("field", ["DATABASE_URL", "EVAL_DATABASE_URL"])
@pytest.mark.parametrize("url", ["postgresql://registry:pw-SENTINEL@127.0.0.1/registry",
                                 "postgresql+psycopg2://registry:pw-SENTINEL@127.0.0.1/registry",
                                 "mysql://registry:pw-SENTINEL@127.0.0.1/registry", "::pw-SENTINEL::"])
def test_database_url_other_dialect_is_rejected_without_leaking(field: str, url: str) -> None:
    """G3: 드라이버를 적지 않은 postgresql://도 거부한다. 오류 메시지에 비밀번호·입력값이 없다(G36)."""
    with pytest.raises(ValidationError) as info:
        load_settings(environ={**TEST_ENV, field: url}, dotenv_path=None)
    assert "pw-SENTINEL" not in str(info.value)
    assert "main-secret-pw" not in str(info.value)  # 다른 비밀 값(NEO4J_PASSWORD)도 입력 사전으로 새지 않는다


def test_eval_database_url_defaults_to_empty(settings: Settings) -> None:
    assert settings.EVAL_DATABASE_URL == ""


def test_env_example_database_urls_pass_dialect_check() -> None:
    """.env.example의 PostgreSQL URL(비밀번호는 ${...} 보간)이 방언 검증을 통과한다."""
    example = {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env.example").items() if v is not None}
    assert {"POSTGRES_PASSWORD", "POSTGRES_EVAL_PASSWORD"} <= set(example)
    s = load_settings(environ={**TEST_ENV, "DATABASE_URL": example["DATABASE_URL"],
                               "EVAL_DATABASE_URL": example["EVAL_DATABASE_URL"]}, dotenv_path=None)
    assert s.DATABASE_URL.startswith("postgresql+psycopg://") and s.EVAL_DATABASE_URL.startswith("postgresql+psycopg://")


# ---- proposal_review 절(CR-010 4.4절)

REVIEW_SECTION = {  # 설계서 4.4절의 처음 값
    "web_decisions": True, "max_siblings": 12, "max_concepts_per_scheme": 20, "max_nodes": 150, "max_edges": 400,
    "max_decisions_shown": 20, "max_waiting_reported": 50, "default_page_size": 20, "max_page_size": 100,
    "graph_cache_size": 16, "max_concurrent_graphs": 2, "graph_wait_seconds": 10.0,
}
REVIEW_INT_KEYS = ("max_siblings", "max_concepts_per_scheme", "max_nodes", "max_edges", "max_decisions_shown",
                   "max_waiting_reported", "default_page_size", "max_page_size", "graph_cache_size",
                   "max_concurrent_graphs")


def _with_review(tmp_path: Path, section: str) -> Path:
    """settings.yaml의 proposal_review 절(다음 최상위 키 전까지)만 section으로 바꾼 사본."""
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    replaced, count = re.subn(r"^proposal_review:.*?(?=^\S|\Z)", lambda _: section, text,
                              flags=re.MULTILINE | re.DOTALL)
    assert count == 1, "settings.yaml에 proposal_review 절이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(replaced, encoding="utf-8")
    return path


def _review_yaml(**changes: object) -> str:
    values = {**REVIEW_SECTION, **changes}
    lines = "".join(f"  {k}: {str(v).lower() if isinstance(v, bool) else v}\n" for k, v in values.items())
    return "proposal_review:\n" + lines


def test_proposal_review_section_has_design_values(settings: Settings) -> None:
    assert settings.proposal_review.model_dump() == REVIEW_SECTION


def test_valid_proposal_review_section_is_accepted(tmp_path: Path) -> None:
    path = _with_review(tmp_path, _review_yaml(web_decisions=False, default_page_size=100, graph_wait_seconds=0.5,
                                               max_page_size=PAGE_MAX))
    loaded = load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).proposal_review
    assert (loaded.web_decisions, loaded.default_page_size, loaded.graph_wait_seconds) == (False, 100, 0.5)


@pytest.mark.parametrize("key", REVIEW_INT_KEYS)
@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"2"', "true", "null"])
def test_bad_proposal_review_int_is_rejected(tmp_path: Path, key: str, value: str) -> None:
    path = _with_review(tmp_path, _review_yaml(**{key: value}))
    with pytest.raises(ValidationError, match=key):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize(("key", "value"), [
    ("graph_wait_seconds", "0"), ("graph_wait_seconds", "-1"), ("graph_wait_seconds", '"soon"'),
    ("graph_wait_seconds", "null"), ("web_decisions", '"yes"'), ("web_decisions", "1"), ("web_decisions", "null"),
])
def test_bad_proposal_review_value_is_rejected(tmp_path: Path, key: str, value: str) -> None:
    path = _with_review(tmp_path, _review_yaml(**{key: value}))
    with pytest.raises(ValidationError, match=key):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_proposal_review_page_bounds(tmp_path: Path) -> None:
    """max_page_size는 계약 경계 PAGE_MAX 이하, default_page_size는 max_page_size 이하."""
    for changes, match in (({"max_page_size": PAGE_MAX + 1}, "max_page_size"),
                           ({"default_page_size": 101}, "default_page_size")):
        path = _with_review(tmp_path, _review_yaml(**changes))
        with pytest.raises(ValidationError, match=match):
            load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


@pytest.mark.parametrize("section", [
    _review_yaml(max_graph_depth=3),  # 모르는 키
    "proposal_review:\n  web_decisions: true\n",  # 키가 빠짐
    "",  # 절 자체가 없음
])
def test_proposal_review_section_rejects_unknown_or_missing_keys(tmp_path: Path, section: str) -> None:
    path = _with_review(tmp_path, section)
    with pytest.raises(ValidationError, match="proposal_review"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_proposal_review_section_is_immutable(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.proposal_review.web_decisions = False  # type: ignore[misc]


# ---------------------------------------------------------------- KAN-96 api.auto_start


def _with_max_waiting(tmp_path: Path, value: str) -> Path:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    assert text.count("    max_waiting: 2\n") == 1, "settings.yaml에 api.auto_start.max_waiting이 하나 있어야 함"
    path = tmp_path / "settings.yaml"
    path.write_text(text.replace("    max_waiting: 2\n", f"    max_waiting: {value}\n"), encoding="utf-8")
    return path


def test_auto_start_section_has_design_values(settings: Settings) -> None:
    assert settings.api.auto_start.model_dump() == {"enabled": True, "max_waiting": 2, "retry_seconds": 30}


@pytest.mark.parametrize("value", ["0", "-1", "1.5", '"2"', "true", "null"])
def test_bad_max_waiting_is_rejected(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValidationError, match="max_waiting"):
        load_settings(environ=TEST_ENV, settings_path=_with_max_waiting(tmp_path, value), dotenv_path=None)


@pytest.mark.parametrize(("value", "ok"), [("19", True), ("20", False), ("21", False)])
def test_max_waiting_must_leave_room_in_the_queue(tmp_path: Path, value: str, ok: bool) -> None:
    """자동 시작이 대기열(max_queue 20)을 다 채우면 사람 작업이 429를 받는다."""
    path = _with_max_waiting(tmp_path, value)
    if ok:
        assert load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).api.auto_start.max_waiting == 19
        return
    with pytest.raises(ValidationError, match="max_queue"):
        load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None)


def test_split_section_has_the_cr012_defaults(settings: Settings) -> None:
    s = settings.split
    assert (s.enabled, s.max_candidates, s.min_header_property_terms, s.label_max_chars, s.confirm_stale_days) == (True, 50, 2, 40, 7)
    assert {"품명", "자재명", "제품명", "Item Name"} <= set(s.item_name_headers)  # Q6
    assert not {"규격", "품번", "Part No.", "Material"} & set(s.item_name_headers)  # 치수·번호·재질 칸이 많다
    assert {"품명 및 규격", "품명/규격", "Product Name", "Description of goods"} <= set(s.item_name_headers)  # 칸 전체 일치 판정용 확장


@pytest.mark.parametrize("words", ["[]", "[품명, '-']", "[a]"])
def test_split_item_name_headers_reject_empty_and_short_words(tmp_path: Path, words: str) -> None:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    bad = tmp_path / "settings.yaml"
    bad.write_text(re.sub(r"item_name_headers: \[.*?\]", f"item_name_headers: {words}", text, count=1), encoding="utf-8")
    with pytest.raises(ValidationError, match="item_name_headers"):
        load_settings(environ=TEST_ENV, settings_path=bad, dotenv_path=None)


def test_split_max_candidates_matches_the_contract_limit(settings: Settings) -> None:
    from registry.contracts import SPLIT_EXCLUDE_MAX

    assert settings.split.max_candidates == SPLIT_EXCLUDE_MAX


def test_split_auto_confirm_is_on_in_the_deployed_settings() -> None:
    """운영 기본값은 켠 상태다(사용자 결정 11/09). 테스트의 settings 픽스처는 수동 확인 경로를 보려고 끈다(tests/conftest.with_auto_confirm)."""
    auto = load_settings(environ=TEST_ENV, dotenv_path=None).split.auto_confirm
    assert (auto.enabled, auto.max_candidates, auto.resolve_ambiguous) == (True, 50, True)


def _with_auto_confirm(tmp_path: Path, block: str) -> Path:
    text = SETTINGS_PATH.read_text(encoding="utf-8")
    bad = tmp_path / "settings.yaml"
    bad.write_text(re.sub(r"  auto_confirm:\n(?:    .*\n)+", block, text, count=1), encoding="utf-8")
    assert bad.read_text(encoding="utf-8") != text
    return bad


@pytest.mark.parametrize(("block", "match"), [
    ("  auto_confirm:\n    enabled: true\n    max_candidates: 51\n    resolve_ambiguous: true\n", "split.max_candidates"),  # 후보 상한을 넘을 수 없다
    ("  auto_confirm:\n    enabled: true\n    max_candidates: 0\n    resolve_ambiguous: true\n", "max_candidates"),
    ("  auto_confirm:\n    enabled: 1\n    max_candidates: 50\n    resolve_ambiguous: true\n", "enabled"),
    ("  auto_confirm:\n    enabled: true\n    max_candidates: 50\n    resolve_ambiguous: true\n    allow_reasons: [hidden_headings]\n",
     "allow_reasons"),
    ("  auto_confirm:\n    enabled: true\n    resolve_ambiguous: true\n", "max_candidates"),
    ("  auto_confirm:\n    enabled: true\n    max_candidates: 50\n", "resolve_ambiguous"),  # 켜고 끄는 키라 빠뜨릴 수 없다
    ("  auto_confirm:\n    enabled: true\n    max_candidates: 50\n    resolve_ambiguous: 1\n", "resolve_ambiguous"),
])
def test_split_auto_confirm_only_tightens(tmp_path: Path, block: str, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        load_settings(environ=TEST_ENV, settings_path=_with_auto_confirm(tmp_path, block), dotenv_path=None)


def test_split_auto_confirm_can_be_tightened(tmp_path: Path) -> None:
    path = _with_auto_confirm(tmp_path, "  auto_confirm:\n    enabled: false\n    max_candidates: 5\n    resolve_ambiguous: false\n")
    auto = load_settings(environ=TEST_ENV, settings_path=path, dotenv_path=None).split.auto_confirm
    assert (auto.enabled, auto.max_candidates, auto.resolve_ambiguous) == (False, 5, False)
