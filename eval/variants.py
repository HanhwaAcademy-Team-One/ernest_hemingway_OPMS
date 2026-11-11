"""KAN-113 실험용 온톨로지 사본(ontology/ 원본은 바꾸지 않는다).

    uv run python eval/variants.py            # eval/ontology_variants/strength_key/ 를 다시 만든다

strength_key: 볼트 계열(Bolt) 중복 판정 핵심 속성에 strengthGrade를 더한 사본(제안서 3단계 '강도 등급을 중복 키에').
  - 컴파일러는 핵심 속성이 계열 제약에 있어야 받으므로 strengthGrade 필수 제약을 Bolt로 올린다
    (HexBolt·HexFlangeBolt 모두 이미 필수라 검증 의미는 같다).
  - 버전은 0.11.100(원본 0.11.0 기준. 원본 형식이 숫자 세 자리만 받아 실제 다음 버전(0.11.1·0.12.0)과 겹치지 않게 고른 실험 표시다.
    평가 DB는 prepare가 비우고 올리므로 운영 버전과 섞이지 않고, 실험 메타데이터에 사본 폴더도 남긴다).
평가 DB에만 올린다: registry eval prepare --src eval/ontology_variants/strength_key --seed-dir data/seed_kan113.
실험이 끝나면 --src 없이 다시 prepare해 원래 온톨로지로 되돌린다. eval prepare는 커밋된 원본만 받으므로 이 사본도 커밋한다.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VARIANTS_DIR = ROOT / "eval" / "ontology_variants"
STRENGTH_KEY = "strength_key"
STRENGTH_KEY_VERSION = "0.11.100"

EDITS: dict[str, list[tuple[str, str]]] = {
    "classes.yaml": [("      - {prop: pitch, weight: 1}\n  HexBolt:",
                      "      - {prop: pitch, weight: 1}\n      - {prop: strengthGrade, weight: 1}   # KAN-113 실험\n  HexBolt:")],
    "constraints.yaml": [("    pitch:            {required: true}\n  HexBolt:",
                          "    pitch:            {required: true}\n    strengthGrade:    {required: true}   # KAN-113 실험\n  HexBolt:")],
}


def replace_once(text: str, old: str, new: str, name: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"{name}: 바꿀 자리를 정확히 하나 찾지 못했다(원본 온톨로지가 바뀌었으면 EDITS를 맞춘다): {old!r}")
    return text.replace(old, new)


def build_strength_key(src: Path = ROOT / "ontology", out: Path = VARIANTS_DIR / STRENGTH_KEY) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    for name, edits in EDITS.items():
        path = out / name
        text = path.read_bytes().decode("utf-8")
        for old, new in edits:
            text = replace_once(text, old, new, name)
        path.write_bytes(text.encode("utf-8"))
    meta = out / "ontology.yaml"
    text = meta.read_bytes().decode("utf-8")
    first = text.splitlines()[0]
    if not first.startswith("version: "):
        raise ValueError(f"ontology.yaml 첫 줄이 version이 아니다: {first!r}")
    meta.write_bytes(text.replace(first, f"version: {STRENGTH_KEY_VERSION}", 1).encode("utf-8"))
    return out


def main() -> int:
    out = build_strength_key()
    sys.stdout.buffer.write(f"실험용 온톨로지 사본: {out.relative_to(ROOT).as_posix()} ({STRENGTH_KEY_VERSION})\n".encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
