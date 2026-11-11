"""로봇(HCR-12A) 체결부품 시연 데이터를 만든다(PDM에서 CAD를 불러온 뒤 OPMS에 등록하고, 다시 PDM 품목과 맞춰 보는 시연).

만드는 파일(data/samples/robot):
- R01 소켓 헤드 캡 볼트 사양서(csv): OPMS에 올려 등록할 부품 5개
- R02 로봇 설치 체결부품 사양서(xlsx): 볼트·와셔. 값은 매뉴얼 3.3·3.6에서 왔다
- R03 HCR-12A CAD BOM(csv): STEP 조립 구조에서 읽은 구조와 수량(PDM이 CAD를 불러온 모습)
- R05·R06 PDM CAD 가져오기 사양서(csv): PDM이 CAD에서 읽은 볼트를 OPMS에 올려 중복 판정(같음·후보)을 보는 입력. R05는 재질·표면처리가 빈 가져온 직후, R06은 설계자가 입력한 뒤
- R04 예상 매칭 표(csv): CAD 볼트가 등록된 부품과 같음·후보·미매칭이 되는 경우. OPMS의 실제 유사도 함수(similarity.py)로 계산한다

값의 출처: 규격·길이는 CAD·매뉴얼에서 읽었고, 재질·표면처리·강도 등급·육각구멍 크기는 CAD·매뉴얼에 없어 시연용으로 채웠다(각 파일의 '값 출처' 칸).
R04를 만들려면 소켓 헤드 캡 볼트 분류(SocketHeadBolt)가 든 온톨로지 디렉터리가 필요하다(`--ontology`). 이 분류는 승인 전 초안이다.

사용: uv run --no-sync python scripts/gen_demo_robot.py --ontology <SocketHeadBolt가 든 ontology 복사본> [--out data/samples/robot]
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from openpyxl import Workbook

from registry.config import DedupeSettings
from registry.ontology.compile import compile_ontology
from registry.similarity import score_candidates

# 12A STEP 조립 구조(상위 반복 횟수를 곱한 총수량이 아니라 한 조립품 안의 수량). 유형: A=조립품, P=자체 부품, S=규격품
BOM_12A: list[tuple[int, str, str, str, int]] = [
    (0, "", "BODY_HCR12A_R00_3D_ASM", "A", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_1ST_ARM_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_1ST_ARM_ASSY_R1_ASM", "BOLT-M4X25", "S", 20),
    (2, "HCR12A_1ST_ARM_ASSY_R1_ASM", "HCR12A_1ST_ARM_COVER_R1", "P", 1),
    (2, "HCR12A_1ST_ARM_ASSY_R1_ASM", "HCR12A_1ST_ARM_R1", "P", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_2ND_ARM_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_2ND_ARM_ASSY_R1_ASM", "BOLT-M4X15", "S", 18),
    (2, "HCR12A_2ND_ARM_ASSY_R1_ASM", "HCR12A_2ND_ARM_COVER_A_R1", "P", 1),
    (2, "HCR12A_2ND_ARM_ASSY_R1_ASM", "HCR12A_2ND_ARM_COVER_B_R1", "P", 1),
    (2, "HCR12A_2ND_ARM_ASSY_R1_ASM", "HCR12A_2ND_ARM_R1", "P", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_J1_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_J1_ASSY_R1_ASM", "BOLT-M3X8", "S", 12),
    (2, "HCR12A_J1_ASSY_R1_ASM", "CONNECTOR-HAN_3A_AGG_QB_K_1_1", "S", 1),
    (2, "HCR12A_J1_ASSY_R1_ASM", "CONNECTOR-JL05_2A20_29_1_1", "S", 1),
    (2, "HCR12A_J1_ASSY_R1_ASM", "HCR12A_BOTTOM_COVER_R1", "P", 1),
    (2, "HCR12A_J1_ASSY_R1_ASM", "HCR12A_J1_HOUSING_R1", "P", 1),
    (2, "HCR12A_J1_ASSY_R1_ASM", "HCR12A_UTILITY_PANEL_R1", "P", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_J2_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_J2_ASSY_R1_ASM", "BOLT-M4", "S", 16),
    (2, "HCR12A_J2_ASSY_R1_ASM", "HCR12A_J1_HOUSING_COVER_R1", "P", 1),
    (2, "HCR12A_J2_ASSY_R1_ASM", "HCR12A_J2_HOUSING_COVER_R1", "P", 1),
    (2, "HCR12A_J2_ASSY_R1_ASM", "HCR12A_J2_HOUSING_R1", "P", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_J3_J4_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_J3_J4_ASSY_R1_ASM", "BOLT-M3X15", "S", 13),
    (2, "HCR12A_J3_J4_ASSY_R1_ASM", "HCR12A_J3_HOUSING_COVER_R1", "P", 1),
    (2, "HCR12A_J3_J4_ASSY_R1_ASM", "HCR12A_J3_J4_HOUSING_R1", "P", 1),
    (2, "HCR12A_J3_J4_ASSY_R1_ASM", "HCR12A_J4_HOUSING_COVER_R1", "P", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_J5_J6_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_J5_J6_ASSY_R1_ASM", "BOLT-M3X15", "S", 8),
    (2, "HCR12A_J5_J6_ASSY_R1_ASM", "HCR12A_J5_J6_HOUSING_COVER_R1", "P", 1),
    (2, "HCR12A_J5_J6_ASSY_R1_ASM", "HCR12A_J5_J6_HOUSING_R1", "P", 1),
    (1, "BODY_HCR12A_R00_3D_ASM", "HCR12A_TOOL_IO_ASSY_R1_ASM", "A", 1),
    (2, "HCR12A_TOOL_IO_ASSY_R1_ASM", "BOLT-M4", "S", 7),
    (2, "HCR12A_TOOL_IO_ASSY_R1_ASM", "HCR12A_TOOL_IO_MOUNT_R1", "P", 1),
    (2, "HCR12A_TOOL_IO_ASSY_R1_ASM", "HCR_TOOL_IO_CON_ECAT", "S", 1),
    (2, "HCR12A_TOOL_IO_ASSY_R1_ASM", "HCR_TOOL_IO_CON_GPIO", "S", 2),
]
KIND = {"A": "조립품", "P": "부품", "S": "규격품"}
PROP_KO = {"threadSize": "나사 규격", "pitch": "피치", "length": "길이", "material": "재질", "surfaceTreatment": "표면처리"}
# CAD 이름에서 읽은 볼트 규격·길이(길이가 이름에 없으면 None). 피치는 ISO 보통 나사 값(OPMS 피치 표와 같다)
CAD_BOLT = {
    "BOLT-M3X8": ("M3", 0.5, 8.0), "BOLT-M3X15": ("M3", 0.5, 15.0), "BOLT-M4": ("M4", 0.7, None),
    "BOLT-M4X15": ("M4", 0.7, 15.0), "BOLT-M4X25": ("M4", 0.7, 25.0),
}
CAD_DESC = {  # STEP에 남은 표준 부품 설명(실제로 확인된 것만)
    "BOLT-M4X15": "SCREW-SOCKET_HEAD_CAP_SCREW-M4X15;0.7,15",
}

# 등록할 소켓 헤드 캡 볼트(R01). (품명, 규격, 피치, 길이, 재질 표기, 재질 코드, 표면처리 표기, 표면처리 코드, 강도 등급, 육각구멍, 사용 위치)
R01 = [
    ("M3", 0.5, 8, "SCM435", "SCM435", "아연도금", "ZincPlated", "12.9", 2.5, "J1 관절 조립(12A)"),
    ("M3", 0.5, 15, "SCM435", "SCM435", "아연도금", "ZincPlated", "12.9", 2.5, "J3·J4, J5·J6 관절 조립(12A)"),
    ("M4", 0.7, 10, "SCM435", "SCM435", "아연도금", "ZincPlated", "12.9", 3.0, "접지 연결(매뉴얼 3.3 M4*10)"),
    ("M4", 0.7, 15, "SCM435", "SCM435", "아연도금", "ZincPlated", "12.9", 3.0, "2번 암 조립(12A)"),
    ("M4", 0.7, 15, "SUS304", "SUS304", "무처리", "Plain", "A2-70", 3.0, "스테인리스 대체품(시연용 가상)"),
]
# 로봇 설치 체결부품(R02, 매뉴얼 3.3·3.6). 머리 모양은 매뉴얼에 없어 육각볼트로 가정했다(시연용)
R02_BOLTS = [
    ("M6", 1.0, 15, "SCM435", "아연도금", "10.9", "HCR-3A 로봇 고정", "30"),
    ("M8", 1.25, 15, "SCM435", "아연도금", "10.9", "HCR-5A 로봇 고정", "45"),
    ("M12", 1.75, 25, "SCM435", "아연도금", "10.9", "HCR-12A 로봇 고정", "140"),
    ("M14", 2.0, 45, "SS400", "아연도금", "8.8", "컨트롤러 고정(45mm 이상)", ""),
    ("M6", 1.0, None, "SS400", "아연도금", "8.8", "툴 고정(길이는 툴에 따라 다르다)", ""),
]
R02_WASHER = ("M14", 15.0, 28.0, 2.5, "SS400", "아연도금", "컨트롤러 고정용 평 와셔(M14 볼트와 조합)")


def write_csv(path: Path, rows: list[list[object]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def make_r01(out: Path) -> None:
    rows: list[list[object]] = [
        ["문서명", "HCR-12A 소켓 헤드 캡 볼트 사양서(시연용)"], ["작성일", "2026-11-11"],
        ["NO", "품명", "규격", "피치", "길이(mm)", "재질", "표면처리", "강도 등급", "육각구멍 크기(mm)", "사용 위치", "값 출처"],
    ]
    for n, (size, pitch, length, mat, _mc, surf, _sc, grade, sock, where) in enumerate(R01, 1):
        rows.append([n, "육각구멍붙이볼트", size, pitch, length, mat, surf, grade, sock, where,
                     "규격·길이: CAD·매뉴얼 / 재질·표면처리·강도 등급·육각구멍: 시연용 가상 값"])
    write_csv(out / "R01_hcr12a_socket_head_bolts.csv", rows)


def make_r02(out: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "볼트"
    ws.append(["문서명", "HCR 로봇 설치 체결부품 사양서(시연용)"])
    ws.append(["품명", "규격", "피치", "길이(mm)", "재질", "표면처리", "강도 등급", "용도", "체결 토크(Nm)", "값 출처"])
    for size, pitch, length, mat, surf, grade, use, torque in R02_BOLTS:
        ws.append(["육각볼트", size, pitch, length, mat, surf, grade, use, torque or None,
                   "규격·길이·토크: 매뉴얼 3.3·3.6 / 재질·표면처리·강도 등급·머리 모양: 시연용 가정"])
    w2 = wb.create_sheet("와셔")
    w2.append(["문서명", "HCR 컨트롤러 고정용 와셔(시연용)"])
    w2.append(["품명", "규격", "내경(mm)", "외경(mm)", "두께(mm)", "재질", "표면처리", "용도", "값 출처"])
    size, inner, outer, thick, mat, surf, use = R02_WASHER
    w2.append(["평와셔", size, inner, outer, thick, mat, surf, use, "규격: 매뉴얼 3.6 / 치수·재질·표면처리: 시연용(ISO 7089 관례 값)"])
    wb.save(out / "R02_hcr_mounting_hardware.xlsx")


def make_r03(out: Path) -> None:
    rows: list[list[object]] = [["레벨", "상위 조립품", "CAD 부품명", "유형", "수량(상위 안)", "규격(CAD 이름에서)", "길이(mm)", "CAD 설명", "비고"]]
    for level, parent, name, kind, qty in BOM_12A:
        size, _p, length = CAD_BOLT.get(name, (None, None, None))
        note = ""
        if name in CAD_BOLT:
            note = "소켓 헤드 캡 볼트로 가정(CAD 설명이 확인된 것은 BOLT-M4X15뿐)" if name != "BOLT-M4X15" else "CAD 설명으로 소켓 헤드 캡 볼트 확인"
            if length is None:
                note += ". 길이가 이름에 없다"
        rows.append([level, parent, name, KIND[kind], qty, size or "", "" if length is None else int(length), CAD_DESC.get(name, ""), note])
    write_csv(out / "R03_hcr12a_cad_bom.csv", rows)


def make_r05_r06(out: Path) -> None:
    """PDM이 CAD에서 읽은 볼트를 사양서 표로 내보낸 모습. OPMS에 올리면 기존 중복 판정 화면이 같음·후보를 보여 준다."""
    head = ["NO", "CAD 부품명", "품명", "규격", "길이(mm)", "재질", "표면처리", "비고"]
    names = ["BOLT-M3X8", "BOLT-M3X15", "BOLT-M4", "BOLT-M4X15", "BOLT-M4X25"]

    def rows(material: str, surface: str, note: str) -> list[list[object]]:
        body: list[list[object]] = []
        for n, name in enumerate(names, 1):
            size, _pitch, length = CAD_BOLT[name]
            body.append([n, name, "육각구멍붙이볼트", size, "" if length is None else int(length), material, surface, note])
        return body

    r05 = [["문서명", "PDM CAD 가져오기: HCR-12A 볼트(재질·표면처리 없음, 시연용)"], ["작성일", "2026-11-11"], head, *rows("", "", "CAD에 재질·표면처리가 없다")]
    write_csv(out / "R05_pdm_cad_import_hcr12a_bolts.csv", r05)
    r06 = [["문서명", "PDM 입력 후: HCR-12A 볼트(재질·표면처리 입력, 시연용)"], ["작성일", "2026-11-11"], head,
           *rows("SCM435", "아연도금", "설계자가 PDM에서 입력(시연용)")]
    r06.append([6, "BOLT-M4X15", "육각구멍붙이볼트", "M4", 15, "SUS304", "무처리", "스테인리스로 입력한 경우(시연용)"])
    write_csv(out / "R06_pdm_after_input_hcr12a_bolts.csv", r06)


def registered() -> list[dict[str, object]]:
    return [{"part_no": f"R01-{n}", "class_code": "SocketHeadBolt",
             "values": {"threadSize": size, "pitch": pitch, "length": float(length), "material": mc, "surfaceTreatment": sc}}
            for n, (size, pitch, length, _m, mc, _s, sc, _g, _k, _w) in enumerate(R01, 1)]


def pv(value: object) -> dict[str, object]:
    return {"value": value}


def make_r04(out: Path, ontology: Path) -> list[list[object]]:
    snapshot = compile_ontology(ontology)
    cfg = DedupeSettings(confirmed=0.95, suspected=0.70, top_k=5)
    parts = registered()
    scenarios = [("1 가져온 직후(재질·표면처리 없음)", None, None), ("2 설계자가 재질·표면처리를 입력(SCM435·아연도금)", "SCM435", "ZincPlated"),
                 ("3 설계자가 스테인리스로 입력(SUS304·무처리)", "SUS304", "Plain")]
    rows: list[list[object]] = [["CAD 부품명", "시나리오", "비교한 값", "판정", "상대 부품", "점수", "사유"]]
    for name, (size, pitch, length) in CAD_BOLT.items():
        for label, mat, surf in scenarios:
            if name not in ("BOLT-M4X15", "BOLT-M4") and label.startswith("3"):
                continue
            values = {"threadSize": pv(size), "pitch": pv(pitch), "length": pv(length), "material": pv(mat), "surfaceTreatment": pv(surf)}
            cands = [p for p in parts if p["values"]["threadSize"] == size]  # 블로킹: 나사 규격이 같은 부품만
            found = score_candidates(snapshot, "SocketHeadBolt", values, cands, cfg=cfg, decimal_places=2)
            shown = f"{size}·피치{pitch}·길이{'모름' if length is None else int(length)}·재질{mat or '없음'}·표면처리{surf or '없음'}"
            if not found:
                rows.append([name, label, shown, "미매칭", "", "", "같은 규격 부품과 점수 0.70 미만(길이 등이 다르다). OPMS에 새로 등록해야 한다"])
                continue
            for c in found:
                verdict = "같음" if c["verdict"] == "confirmed" else "후보"
                empty = [PROP_KO[k] for k, v in values.items() if v["value"] is None]
                differs = [PROP_KO[k] for k in c["conflicts"]]
                if verdict == "같음":
                    why = "모든 핵심 속성이 같다"
                elif empty:
                    why = f"CAD에 {'·'.join(empty)} 값이 없어 확정하지 못한다(나머지는 같다)" + (f". {'·'.join(differs)}은 다르다" if differs else "")
                else:
                    why = f"{'·'.join(differs)}만 다르다. 같은 부품인지 사람이 판단한다"
                rows.append([name, label, shown, verdict, f"{c['part_no']}", f"{c['score']:.2f}", why])
    write_csv(out / "R04_expected_matching.csv", rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ontology", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/samples/robot"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    make_r01(args.out)
    make_r02(args.out)
    make_r03(args.out)
    make_r05_r06(args.out)
    rows = make_r04(args.out, args.ontology)
    print(f"R01~R04 생성: {args.out} (R04 {len(rows) - 1}행)")


if __name__ == "__main__":
    main()
