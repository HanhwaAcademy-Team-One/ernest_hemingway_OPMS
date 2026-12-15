"""협력사·단가 저장 값의 정규형(KAN-supplier-price 3·6절).

(협력사, 부품) 쌍의 단가는 Neo4j 관계 `SUPPLIES`와 인메모리 저장소에 **같은 문자열**로 저장·비교한다(float 금지).
정규형은 이 모듈의 함수 하나씩이고, 두 저장소 구현·reconcile·파이프라인이 모두 이것만 쓴다.
- 단가: Decimal을 지수 없이 쓴 십진 문자열(후행 0과 불필요한 소수점을 뗀다). 120.00 → "120", 1.2E+2 → "120", 0.50 → "0.5"
- 통화: 앞뒤 공백을 뗀 대문자 코드. 어떤 코드가 유효한 통화인지(개념 검증)는 온톨로지·파이프라인이 본다(여기서는 빈 값만 막는다)
양수 여부는 보지 않는다(price_not_positive는 파이프라인 validate의 몫). 유한한 수인지와 길이 상한만 본다.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

# 저장 길이 상한. Decimal('1E+999999999')처럼 지수만 큰 입력이 수 GB 문자열이 되지 않게 지수로 먼저 막는다
MAX_PRICE_INTEGER_DIGITS = 30
MAX_PRICE_FRACTION_DIGITS = 12


class InvalidSupplyValue(ValueError):
    """단가·통화·협력사 코드를 저장 정규형으로 만들 수 없다."""


def normalize_unit_price(value: Decimal | str | int) -> str:
    """단가의 정규형 문자열. float·bool은 받지 않는다(이진 부동소수점이라 값이 어긋난다)."""
    if isinstance(value, bool) or not isinstance(value, Decimal | str | int):
        raise InvalidSupplyValue(f"단가는 Decimal·문자열·정수만 받는다({type(value).__name__})")
    try:
        number = Decimal(value.strip() if isinstance(value, str) else value)
    except InvalidOperation as exc:
        raise InvalidSupplyValue(f"단가를 숫자로 읽을 수 없다: {value!r}") from exc
    if not number.is_finite():
        raise InvalidSupplyValue(f"단가가 유한한 수가 아니다: {value!r}")
    if number == 0:
        return "0"  # -0·0.00을 하나로
    if number.adjusted() >= MAX_PRICE_INTEGER_DIGITS or number.adjusted() < -MAX_PRICE_FRACTION_DIGITS - 1:
        raise InvalidSupplyValue(f"단가의 자릿수가 범위를 벗어났다(정수부 {MAX_PRICE_INTEGER_DIGITS}자리, "
                                 f"소수부 {MAX_PRICE_FRACTION_DIGITS}자리까지): {value!r}")
    # format(f)은 Decimal 컨텍스트 정밀도(28자리)로 자르지 않는다(normalize()는 자른다)
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    fraction = text.partition(".")[2]
    if len(fraction) > MAX_PRICE_FRACTION_DIGITS:
        raise InvalidSupplyValue(f"단가의 소수부가 {MAX_PRICE_FRACTION_DIGITS}자리를 넘는다: {value!r}")
    return text


def normalize_currency(code: str) -> str:
    """통화 코드의 정규형(앞뒤 공백 제거 + 대문자). 비어 있으면 InvalidSupplyValue."""
    if not isinstance(code, str) or not code.strip():
        raise InvalidSupplyValue("통화 코드가 비어 있다")
    return code.strip().upper()


def check_supplier_code(code: str) -> str:
    """협력사 코드를 그대로 돌려준다. 비어 있거나 공백·제어 문자·'|'(협력사 품번 비교 키 `협력사|키`의 구분자)가 있으면 InvalidSupplyValue."""
    if not isinstance(code, str) or not code or code != code.strip() or any(c.isspace() or not c.isprintable() or c == "|" for c in code):
        raise InvalidSupplyValue(f"협력사 코드로 쓸 수 없다: {code!r} (빈 값, 공백·제어 문자, '|' 불가)")
    return code


def check_supplier_name(name: str) -> str:
    """협력사 이름. 앞뒤 공백을 뗀 값이 비어 있으면 InvalidSupplyValue."""
    if not isinstance(name, str) or not name.strip():
        raise InvalidSupplyValue("협력사 이름이 비어 있다")
    return name.strip()
