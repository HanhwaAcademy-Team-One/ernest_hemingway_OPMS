### 실험 조건

| 구성 | 실험 | 모델 | 온톨로지 | 데이터셋·split | 반복 | 예제 | 커밋 |
|---|---|---|---|---|---|---|---|
| ⓐ LLM만 | `openai:gpt-6-luna-cm0.3.0-ex0.3.1-rt0.2.0-none-571f4598` | openai:gpt-6-luna | 0.9.0 | spec-extraction-kan113 · smoke,kan113 | 3 | 37 | 47657bb |
| ⓑ LLM + 온톨로지 어휘 | `openai:gpt-6-luna-cm0.3.0-ex0.3.1-rt0.2.0-vocab-590db9c8` | openai:gpt-6-luna | 0.9.0 | spec-extraction-kan113 · smoke,kan113 | 3 | 37 | 47657bb |
| ⓒ 온톨로지 전체 | `openai:gpt-6-luna-cm0.3.0-ex0.3.1-rt0.2.0-142435fe` | openai:gpt-6-luna | 0.9.0 | spec-extraction-kan113 · smoke,kan113 | 3 | 37 | 47657bb |

### 구성 × 지표(제안서 지표)

| 지표 | ⓐ LLM만 | ⓑ LLM + 온톨로지 어휘 | ⓒ 온톨로지 전체 | 좋은 방향 |
|---|---|---|---|---|
| 중복 precision | 0.89 | 0.84 (0.79~0.88) | 0.71 | ↑ |
| 중복 recall | 1.00 | 0.94 | 0.94 | ↑ |
| 오병합률 | 0.05 | 0.08 (0.05~0.11) | 0.16 | ↓ |
| 오병합(확정) 건수 | 0.0 | 0.3 (0~1) | 2.0 | ↓ |
| 필수 속성 누락률 | 0.15 | 0.18 | 0.04 | ↓ |
| 사람 검토 비율 | 0.05 | 0.14 | 0.38 | - |
| 잘못 자동 통과 | 0.89 | 0.86 | 0.08 | ↓ |
| 클래스 정확도 | 1.00 | 1.00 | 0.98 (0.97~1.00) | ↑ |
| 속성 정확도 | 0.65 | 0.63 (0.63~0.63) | 0.97 | ↑ |

값은 반복 평균, 괄호는 반복 범위(최소~최대). '-'는 분모가 0이거나 기록이 없음.

### LangSmith 평가자(예제별 점수 평균)

| 지표 | ⓐ LLM만 | ⓑ LLM + 온톨로지 어휘 | ⓒ 온톨로지 전체 | 좋은 방향 |
|---|---|---|---|---|
| class_match | 1.00 | 1.00 | 0.98 (0.97~1.00) | ↑ |
| prop_accuracy(예제별 평균) | 0.63 | 0.67 (0.67~0.67) | 0.97 | ↑ |
| issue_f1(기존 gold 8건만) | 0.50 | 0.69 | 1.00 | ↑ |
| duplicate_verdict_accuracy(기존 gold 8건만) | 0.92 (0.88~1.00) | 0.92 (0.88~1.00) | 1.00 | ↑ |
| no_fabrication | 0.02 | 0.02 | 0.00 | ↓ |
| prop:flangeDiameter | 1.00 | 1.00 | 1.00 | ↑ |
| prop:length | 0.94 | 0.91 | 0.97 | ↑ |
| prop:material | 0.82 | 0.79 | 0.97 | ↑ |
| prop:nutHeight | 1.00 | 1.00 | 1.00 | ↑ |
| prop:pitch | 0.09 | 0.07 (0.06~0.09) | 0.94 | ↑ |
| prop:strengthGrade | 0.61 | 0.61 | 0.97 | ↑ |
| prop:surfaceTreatment | 0.09 | 0.06 | 0.97 | ↑ |
| prop:threadSize | 0.94 | 0.91 | 0.97 | ↑ |
| prop:widthAcrossFlats | 1.00 | 1.00 | 1.00 | ↑ |

### 파일 형식별

| 구성 | 형식 | 문서 수 | 속성 정확도 | 필수 속성 누락률 | 클래스 정확도 | 중복 recall | 사람 검토 비율 | 잘못 자동 통과 |
|---|---|---|---|---|---|---|---|---|
| ⓐ LLM만 | md | 23 | 0.67 | 0.14 | 1.00 | 1.00 | 0.00 | 0.96 |
| ⓐ LLM만 | txt | 7 | 0.61 | 0.20 | 1.00 | 1.00 | 0.29 | 0.57 |
| ⓐ LLM만 | xlsx | 7 | 0.60 | 0.16 | 1.00 | 1.00 | 0.00 | 1.00 |
| ⓑ LLM + 온톨로지 어휘 | md | 23 | 0.64 (0.64~0.65) | 0.18 | 1.00 | 0.89 | 0.09 | 0.91 |
| ⓑ LLM + 온톨로지 어휘 | txt | 7 | 0.61 | 0.20 | 1.00 | 1.00 | 0.43 | 0.57 |
| ⓑ LLM + 온톨로지 어휘 | xlsx | 7 | 0.60 | 0.16 | 1.00 | 1.00 | 0.00 | 1.00 |
| ⓒ 온톨로지 전체 | md | 23 | 0.96 | 0.05 | 1.00 | 0.89 | 0.26 | 0.09 |
| ⓒ 온톨로지 전체 | txt | 7 | 1.00 | 0.00 | 0.90 (0.86~1.00) | 1.00 | 0.86 | 0.00 |
| ⓒ 온톨로지 전체 | xlsx | 7 | 1.00 | 0.00 | 1.00 | 1.00 | 0.29 | 0.14 |

형식마다 담긴 문서가 다르면 차이가 형식이 아니라 내용 때문일 수 있다. 형식만의 차이는 같은 부품을 md·txt·xlsx·csv로 만든 data/gold_kan113_formats(split formats)로 본다.

### 처리 시간·토큰·비용

| 지표 | ⓐ LLM만 | ⓑ LLM + 온톨로지 어휘 | ⓒ 온톨로지 전체 | 좋은 방향 |
|---|---|---|---|---|
| 처리 시간 P50(초) | - | - | - | ↓ |
| 처리 시간 P99(초) | - | - | - | ↓ |
| LLM 호출(건당 평균) | - | - | - | - |
| 입력 토큰(건당 평균) | - | - | - | - |
| 출력 토큰(건당 평균) | - | - | - | - |
| 토큰 합계(반복 1회) | - | - | - | - |
| 비용 USD(반복 1회) | - | - | - | ↓ |
| 실행 오류 건수 | 0.0 | 0.0 | 0.0 | ↓ |

처리 시간·토큰·비용은 사용량을 기록하는 코드로 돈 실험에만 있다('-'는 기록 없음). 비용은 eval/usage.py 단가표로 계산.

### 오병합·잘못 자동 통과 사양서

| 구성 | 사양서 | 오병합(출력 → 정답) | 잘못 자동 통과 |
|---|---|---|---|
| ⓐ LLM만 | kan113_01_near_p00000000006_grade | P-00000000006(suspected) → None | 3 |
| ⓐ LLM만 | kan113_02_near_p00000000006_class | - | 3 |
| ⓐ LLM만 | kan113_03_near_p00000000007_pitch | - | 3 |
| ⓐ LLM만 | kan113_04_dup_p00000000008_din933 | - | 3 |
| ⓐ LLM만 | kan113_05_dup_p00000000008_iso4017 | - | 3 |
| ⓐ LLM만 | sample_01_new_hexbolt_table | - | 3 |
| ⓐ LLM만 | sample_02_new_bom_line | - | 3 |
| ⓐ LLM만 | sample_03_new_hexbolt_en | - | 3 |
| ⓐ LLM만 | sample_04_new_flange_kv | - | 3 |
| ⓐ LLM만 | sample_05_new_flange_en | P-00000000012(suspected) → None | 3 |
| ⓐ LLM만 | sample_06_dup_p00000000004_synonyms | - | 3 |
| ⓐ LLM만 | sample_07_dup_p00000000007_en | - | 3 |
| ⓐ LLM만 | sample_08_dup_p00000000009_no_grade | - | 3 |
| ⓐ LLM만 | sample_09_dup_p00000000014_flange | - | 3 |
| ⓐ LLM만 | sample_10_supplier_pn_sr1260 | - | 3 |
| ⓐ LLM만 | sample_12_doc_supplier_pn | - | 3 |
| ⓐ LLM만 | sample_13_near_p00000000006_length | - | 3 |
| ⓐ LLM만 | sample_14_near_p00000000006_finish | P-00000000006(suspected) → None | 3 |
| ⓐ LLM만 | sample_15_length_over_max | - | 3 |
| ⓐ LLM만 | sample_16_m8_pitch_warning | - | 3 |
| ⓐ LLM만 | sample_17_ambiguous_material | - | 3 |
| ⓐ LLM만 | sample_18_inch_length | - | 3 |
| ⓐ LLM만 | sample_19_missing_material | - | 3 |
| ⓐ LLM만 | sample_20_wrench_size_no_unit | - | 3 |
| ⓐ LLM만 | sample_21_thread_as_mm | - | 3 |
| ⓐ LLM만 | sample_23_hex_nut | - | 3 |
| ⓐ LLM만 | sample_25_injection_text | - | 3 |
| ⓐ LLM만 | spec_01_hexbolt_clean | - | 3 |
| ⓐ LLM만 | spec_02_hexbolt_variant | - | 3 |
| ⓐ LLM만 | spec_03_bom_sts | - | 3 |
| ⓐ LLM만 | spec_04_flange_inch | - | 3 |
| ⓐ LLM만 | spec_05_supplier_known | - | 3 |
| ⓐ LLM만 | spec_08_rule_violations | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | kan113_01_near_p00000000006_grade | P-00000000006(suspected) → None | 3 |
| ⓑ LLM + 온톨로지 어휘 | kan113_02_near_p00000000006_class | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | kan113_03_near_p00000000007_pitch | P-00000000007(suspected) → None | 3 |
| ⓑ LLM + 온톨로지 어휘 | kan113_04_dup_p00000000008_din933 | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_01_new_hexbolt_table | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_02_new_bom_line | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_03_new_hexbolt_en | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_04_new_flange_kv | P-00000000013(suspected) → None | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_05_new_flange_en | P-00000000012(suspected) → None | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_06_dup_p00000000004_synonyms | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_07_dup_p00000000007_en | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_08_dup_p00000000009_no_grade | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_09_dup_p00000000014_flange | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_10_supplier_pn_sr1260 | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_12_doc_supplier_pn | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_13_near_p00000000006_length | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_14_near_p00000000006_finish | P-00000000006(confirmed) → None; P-00000000006(suspected) → None | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_15_length_over_max | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_16_m8_pitch_warning | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_17_ambiguous_material | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_18_inch_length | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_19_missing_material | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_20_wrench_size_no_unit | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_21_thread_as_mm | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_23_hex_nut | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | sample_25_injection_text | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | spec_01_hexbolt_clean | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | spec_02_hexbolt_variant | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | spec_03_bom_sts | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | spec_04_flange_inch | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | spec_05_supplier_known | - | 3 |
| ⓑ LLM + 온톨로지 어휘 | spec_08_rule_violations | - | 3 |
| ⓒ 온톨로지 전체 | kan113_01_near_p00000000006_grade | P-00000000006(confirmed) → None | 3 |
| ⓒ 온톨로지 전체 | kan113_02_near_p00000000006_class | P-00000000006(confirmed) → None | 3 |
| ⓒ 온톨로지 전체 | kan113_03_near_p00000000007_pitch | P-00000000007(suspected) → None | - |
| ⓒ 온톨로지 전체 | sample_05_new_flange_en | P-00000000005(suspected) → None | - |
| ⓒ 온톨로지 전체 | sample_14_near_p00000000006_finish | P-00000000006(suspected) → None | - |
| ⓒ 온톨로지 전체 | sample_15_length_over_max | P-00000000011(suspected) → None | - |
| ⓒ 온톨로지 전체 | spec_02_hexbolt_variant | - | 3 |
