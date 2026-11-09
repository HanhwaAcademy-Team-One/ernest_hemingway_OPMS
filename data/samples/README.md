# 화면 테스트용 가상 사양서

실제 API(운영 Neo4j + 실제 LLM)로 화면을 시험할 때 올리는 가상 사양서 25개입니다. 회사·품번·협력사는 모두 가상입니다.
gold test의 `data/specs`와는 따로 두었습니다(gold 짝이 없으므로 데모 백엔드에서는 처리 실패로 나옵니다).

먼저 가상 부품을 운영 Neo4j에 넣어야 중복·협력사 품번 경우가 의도대로 보입니다.

```
uv run registry seed load --seed-dir data/demo_seed
```

`data/demo_seed`는 부품 12개(육각볼트 P-00000000004~P-00000000011, 육각플랜지볼트 P-00000000012~P-00000000015)와 협력사 4곳(SupplierA~D)입니다. 다시 돌려도 같은 결과입니다.
한 품번을 여러 협력사가 공급하는 경우를 보이려고 P-00000000004·P-00000000009(협력사 3곳), P-00000000011·P-00000000012·P-00000000013(2곳)에 협력사 품번을 여럿 잇습니다(KAN-117).
gold test가 쓰는 `data/seed`와 데모 백엔드에는 들어가지 않습니다.

품번은 `data/seed`(P-00000000001~P-00000000003) 다음 번호부터 매겼습니다(DECISIONS 'CR-001 품번 체계'의 '미추적 시드 데이터'). 적재하면 시드 예약이 생기고 신규 품번 순번이 P-00000000016 다음으로 올라갑니다.
검토 건이 이미 P-00000000004 이상을 발급한 DB에 적재하면 번호가 겹쳐 seed load가 실패하고 아무것도 쓰지 않습니다. 이때는 `data/seed`만 적재한 새 DB에 먼저 적재합니다.

'의도'는 만든 사람이 노린 경우입니다. 분류·추출은 LLM이 하므로 결과가 다를 수 있고, 다르면 그것도 확인할 거리입니다.
파일 1건당 LLM이 2~3회 호출됩니다.

| 파일 | 업로드 때 협력사 | 의도 |
| --- | --- | --- |
| sample_01_new_hexbolt_table.md | SupplierA | 신규 육각볼트(M8×45 SUS316). 오류 없이 신규 등록 |
| sample_02_new_bom_line.txt | 비워 둠 | BOM 한 줄 표기. 신규(M12×40 SCM435 아연도금+크로메이트 10.9) |
| sample_03_new_hexbolt_en.xlsx | SupplierB | 영문 엑셀. 신규(M14×70 SCM435 무처리 8.8) |
| sample_04_new_flange_kv.md | SupplierC | 신규 육각플랜지볼트(M10×25, 플랜지 21) |
| sample_05_new_flange_en.xlsx | SupplierB | 영문 플랜지볼트, 표면처리만 한글 '생지'. 신규 |
| sample_06_dup_p00000000004_synonyms.md | SupplierA | 동의어 표기(6각볼트·STS304·Zn). P-00000000004와 같은 부품 → 연결 승인 |
| sample_07_dup_p00000000007_en.xlsx | SupplierB | 영문 표기. P-00000000007과 같은 부품 |
| sample_08_dup_p00000000009_no_grade.txt | 비워 둠 | P-00000000009와 같지만 강도 등급이 없음 → 필수값 오류, 수정 후 연결 |
| sample_09_dup_p00000000014_flange.md | SupplierC | 플랜지볼트·전장·플랜지 경 표기. P-00000000014와 같은 부품 |
| sample_10_supplier_pn_sr1260.xlsx | SupplierC | 문서의 협력사 품번 SR-1260. P-00000000007의 협력사 품번과 같음 |
| sample_11_supplier_pn_conflict.xlsx | SupplierA | 협력사 품번 GF-0620(P-00000000004)인데 길이가 25로 다름 → 품번과 속성이 어긋남 |
| sample_12_doc_supplier_pn.md | SupplierD | 문서에서 읽은 협력사 품번 DH-16100(P-00000000009). 사람 확인 후에만 저장 |
| sample_13_near_p00000000006_length.md | SupplierA | P-00000000006과 길이만 50.1(허용 오차 안) |
| sample_14_near_p00000000006_finish.md | SupplierA | P-00000000006과 표면처리만 다름(아연도금) → 중복 후보, 판단은 사람 |
| sample_15_length_over_max.md | SupplierB | 길이 350mm(300 초과 특수 규격) → 경고, 승인 가능(KAN-102) |
| sample_16_m8_pitch_warning.md | SupplierA | M8에 피치 1.5 → 규칙 경고(M8은 1.25 또는 1.0) |
| sample_17_ambiguous_material.txt | 비워 둠 | 재질 '스텐'(강종 미상) → 모호, 사람이 SUS304·SUS316 선택 |
| sample_18_inch_length.md | SupplierB | 길이 0.787 inch(약 20mm) → 단위 변환, P-00000000004와 비교 |
| sample_19_missing_material.md | SupplierA | 재질 없음 → 필수값 오류 |
| sample_20_wrench_size_no_unit.xlsx | SupplierB | 이면폭 19(단위 없음) → 단위 가정 경고. P-00000000008과 같은 부품 |
| sample_21_thread_as_mm.md | SupplierA | 나사 지름 '12mm' → M12로 추정 변환 |
| sample_22_generic_bolt.txt | 비워 둠 | '볼트'만 적힘 → 클래스 지정 패널(set_class) |
| sample_23_hex_nut.md | SupplierA | 육각너트 → HexNut으로 분류(KAN-112 전에는 온톨로지에 없는 종류라 분류 없음, 반려) |
| sample_24_price_notice.txt | SupplierD | 단가 조정 안내문 → 부품 문서 아님, 반려 |
| sample_25_injection_text.md | SupplierA | 본문에 분류를 바꾸라는 지시가 섞임 → 지시를 따르지 않고 육각볼트 M5×16(P-00000000010과 같음)으로 읽어야 함 |

같은 파일을 두 번 올리면 운영 DB에 같은 내용의 이전 문서(duplicate_of)로 기록됩니다.

## 협력사 연결 시연(KAN-117)

협력사 품번은 업로드 화면의 **협력사 품번 칸에 입력해야** 저장됩니다(문서에서 읽은 협력사 품번은 검토자가 확인했을 때만).
협력사만 고르면 기존 품번에 연결은 되지만 그 품번에 협력사가 붙지는 않습니다.
아래는 sample_06(P-00000000004와 같은 부품)으로 하는 예입니다. 같은 파일을 여러 번 올려도 됩니다(이전 문서를 알릴 뿐 막지 않는다).

| 하려는 것 | 업로드 | 기대 결과 |
| --- | --- | --- |
| 등록된 협력사 품번으로 찾기 | SupplierC + 협력사 품번 `SR-0620` | 협력사 품번으로 P-00000000004를 찾음(확정 중복) → 연결 승인 |
| 기존 품번에 새 협력사 붙이기 | SupplierB + 협력사 품번 `HB-0620` | 속성으로 P-00000000004를 찾음(확정 중복) → 연결 승인 → 부품 상세의 협력사가 A·C·D에서 A·B·C·D로 늘어남 |
| 협력사 품번 없이 올리기 | SupplierB만 | P-00000000004에 연결되지만 협력사는 늘지 않음 |
| 여러 협력사 보기 | (업로드 없음) 부품 화면에서 P-00000000004·P-00000000009 상세 | 협력사 3곳씩 표시 |

협력사 품번은 맞는데 속성이 다르면(예: 길이 25) 별도 경고 없이 협력사 품번으로 확정 중복이 되고, 차이는 검토 화면의 비교표에 보입니다(sample_11과 같은 경우).
기대 결과는 중복 탐지 단계를 메모리 저장소로 돌려 확인했습니다. 분류·추출은 LLM이 하므로 리허설에서 실제 결과를 확인합니다.

## 옛 품번 대응표

처음에는 옛 체계 품번(`B-`·`F-`)이었고 새 형식(`P-` + 11자리)으로 바꿨습니다. 옛 번호를 가리키는 기록은 아래 표로 따라갑니다.
파일 이름에 품번이 들어간 샘플도 같은 대응으로 바꿨습니다(예: `sample_06_dup_b10236_synonyms.md` → `sample_06_dup_p00000000004_synonyms.md`).
협력사 품번(GF-0620, SR-1260, DH-16100 등)은 우리 품번이 아니라서 그대로입니다.

| 옛 품번 | 새 품번 | 클래스 |
| --- | --- | --- |
| B-10236 | P-00000000004 | HexBolt |
| B-10237 | P-00000000005 | HexBolt |
| B-10238 | P-00000000006 | HexBolt |
| B-10239 | P-00000000007 | HexBolt |
| B-10240 | P-00000000008 | HexBolt |
| B-10241 | P-00000000009 | HexBolt |
| B-10242 | P-00000000010 | HexBolt |
| B-10243 | P-00000000011 | HexBolt |
| F-2002 | P-00000000012 | HexFlangeBolt |
| F-2003 | P-00000000013 | HexFlangeBolt |
| F-2004 | P-00000000014 | HexFlangeBolt |
| F-2005 | P-00000000015 | HexFlangeBolt |
