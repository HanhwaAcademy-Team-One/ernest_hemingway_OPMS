"""온톨로지 코드의 명명 규칙(CR-003 E16, 점검 R-2). compile lint와 제안 검사가 이 모듈 하나만 쓴다.

- 클래스·개체 PascalCase, 속성 camelCase, 개념 영숫자(첫 글자 영문자), 체계·규칙 id snake_case(현행 관례)
- 관계는 종류별이다. 계산형(matesWith)은 속성처럼 camelCase, 저장형(SUPPLIES)은 Neo4j 관계 유형 관례인 UPPER_SNAKE
- YAML 1.1 예약어(yes·no·true·false·on·off·null)는 대소문자를 가리지 않고 금지한다. pyyaml이 `On:`·`Null:` 같은 키를
  불·null로 읽어 원본이 조용히 다른 뜻이 된다
- compile.RESERVED_KEYS(:Part 메타 필드)는 어느 종류의 코드로도 쓰지 않는다. 이 모듈은 읽기만 한다
"""

from __future__ import annotations

import re
from typing import Literal

from registry.ontology.compile import RESERVED_KEYS

NameKind = Literal["class", "entity", "property", "concept", "scheme", "rule", "relation"]

# 관계 이름 규칙은 종류(kind)별이다. NAME_RULES["relation"]은 둘 중 하나에 맞으면 되는 합이고, 종류에 맞는지는 compile이 본다
RELATION_NAME_RULES: dict[str, str] = {
    "computed": r"^[a-z][A-Za-z0-9]{1,63}$",
    "stored": r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$",
}

NAME_RULES: dict[NameKind, str] = {
    "class": r"^[A-Z][A-Za-z0-9]{1,63}$",
    "entity": r"^[A-Z][A-Za-z0-9]{1,63}$",
    "property": r"^[a-z][A-Za-z0-9]{1,63}$",
    # 첫 글자는 영문자. 숫자만의 코드(304, 0304, 1_000)는 YAML 1.1이 정수·8진수로 읽어 rules.yaml in:과 시드 값이 어긋난다
    "concept": r"^[A-Za-z][A-Za-z0-9]{0,63}$",
    "scheme": r"^[a-z][a-z0-9_]{1,63}$",
    "rule": r"^[a-z][a-z0-9_]{1,63}$",
    "relation": rf"^(?=.{{2,64}}$)(?:{RELATION_NAME_RULES['computed'][1:-1]}|{RELATION_NAME_RULES['stored'][1:-1]})$",
}
# fullmatch로 쓴다(re.match의 `$`는 끝 줄바꿈 앞에서도 맞는다)
_PATTERNS: dict[NameKind, re.Pattern[str]] = {kind: re.compile(rule) for kind, rule in NAME_RULES.items()}
YAML11_RESERVED = frozenset({"yes", "no", "true", "false", "on", "off", "null"})
KIND_LABELS: dict[NameKind, str] = {"class": "클래스", "entity": "개체", "property": "속성", "concept": "개념", "scheme": "체계",
                                    "rule": "규칙 id", "relation": "관계"}


def name_problem(kind: NameKind, code: str) -> str | None:
    """명명 규칙 위반 사유. 맞으면 None."""
    if not _PATTERNS[kind].fullmatch(code):
        return f"{KIND_LABELS[kind]} 이름 {code!r}이(가) 규칙 {NAME_RULES[kind]}에 맞지 않는다"
    if code.lower() in YAML11_RESERVED:
        return f"{KIND_LABELS[kind]} 이름 {code!r}은(는) YAML 1.1 예약어라 쓸 수 없다"
    if code in RESERVED_KEYS:
        return f"{KIND_LABELS[kind]} 이름 {code!r}은(는) 예약어라 쓸 수 없다"
    return None


def is_valid_name(kind: NameKind, code: str) -> bool:
    return name_problem(kind, code) is None
