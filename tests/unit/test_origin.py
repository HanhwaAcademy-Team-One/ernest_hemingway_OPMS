"""출처 닫힌 목록(CR-002 D2). test_part_no.py에서 옮겨 왔다. 예약 origin과 :Part.record_origin이 이 목록 하나를 쓴다."""

from __future__ import annotations

import pytest

import registry.part_no as part_no
from registry.ontology.compile import RESERVED_KEYS
from registry.origin import ORIGIN_IMPORT, ORIGIN_REVIEW, ORIGIN_SEED, ORIGINS, check_origin


def test_closed_list() -> None:
    assert ORIGINS == ("review", "seed", "import")


def test_named_constants_build_the_closed_list() -> None:
    """닫힌 목록의 값 이름은 origin 한 곳에 있다(R1). 목록은 이름 붙은 상수로 만든다."""
    assert ORIGINS == (ORIGIN_REVIEW, ORIGIN_SEED, ORIGIN_IMPORT)


@pytest.mark.parametrize("origin", ORIGINS)
def test_check_origin_accepts_listed(origin: str) -> None:
    check_origin(origin)


@pytest.mark.parametrize("origin", ["", "erp", "Seed", "manual"])
def test_check_origin_rejects_unlisted(origin: str) -> None:
    with pytest.raises(ValueError, match="출처"):
        check_origin(origin)


@pytest.mark.parametrize("name", ["ORIGIN_REVIEW", "ORIGIN_SEED", "ORIGIN_IMPORT", "ORIGINS", "check_origin"])
def test_part_no_does_not_reexport(name: str) -> None:
    """정의 위치가 둘로 보이지 않게 part_no는 출처 이름을 다시 내보내지 않는다(D2)."""
    assert not hasattr(part_no, name)


def test_record_origin_is_reserved_key() -> None:
    """:Part의 출처 메타 필드는 속성값·목록 검색·평가 DB 지문에서 빠진다(D16)."""
    assert "record_origin" in RESERVED_KEYS
