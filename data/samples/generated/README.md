# 온톨로지 기준 가상 사양서 표

`scripts/gen_ontology_samples.py`가 만든 파일입니다(고정 시드, 다시 만들면 같은 바이트). 회사·품번은 모두 가상입니다.

- 전체 200줄: 성공 190줄(95.0%) · 실패 10줄(5.0%)
- 파일: `bolts.csv`(볼트) · `nuts.csv`(너트) · `washers.csv`(와셔), 줄마다 의도는 `manifest.csv`
- 성공 줄: 필수 속성·형식·하한을 모두 지킨다. 실패 줄: 성공 줄 한 곳을 망가뜨린 것(아래 종류)

| 실패 종류 | 줄 수 |
| --- | --- |
| bad_strength_format | 1 |
| bad_thread_format | 1 |
| flange_diameter_zero | 1 |
| length_below_min | 1 |
| missing_strength_grade | 1 |
| missing_surface_treatment | 1 |
| socket_size_below_min | 1 |
| thickness_zero | 1 |
| unknown_part_name | 1 |
| unresolved_material | 1 |

분류·추출은 LLM이 하므로 의도는 기대일 뿐입니다. `scripts/check_generated_samples.py`가 규칙 검증기로 의도를 확인합니다.
