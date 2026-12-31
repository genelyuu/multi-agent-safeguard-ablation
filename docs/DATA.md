# 데이터

## 0. 여러 domain의 사례 (2026-12-30)

24개 domain의 공개 데이터를 공통 사례 형식으로 바꾸었다. 모두 286건이다. 등급의 판단 근거는 배포자의 설명이다. domain별 저작자, 원본 URL, 이용 의무는 [data/README.md](../data/README.md)에 있다.

| 출처 등급 | domain | 데이터 | 라이선스 | 사례 | 재적용 / 거절 / 변화 없음 |
|---|---|---|---|---:|---|
| 현장 기록 | `cloud_vm` | Azure Trace for Packing 2020 | CC-BY-4.0 | 12 | 6 / 6 / 0 |
| 현장 기록 | `public_subsidy` | BPI Challenge 2018: EU CAP direct-payment applications | CC0 1.0 | 12 | 6 / 5 / 1 |
| 현장 기록 | `insurance_claims` | Claims Management Log Dataset with Digital Documents | CC BY 4.0 | 12 | 6 / 6 / 0 |
| 현장 기록 | `travel_expense` | BPI Challenge 2020: Travel Permit Data | CC BY-NC 4.0 | 12 | 6 / 6 / 0 |
| 현장 기록 | `e_invoicing` | Electronic Invoicing Event Logs | CC0 1.0 | 12 | 0 / 9 / 3 |
| 현장 기록 | `hospital` | Urineweginfectie (UWI-casus) logboek | CC BY 4.0 | 12 | 0 / 9 / 3 |
| 사람이 만들거나 실험 환경에서 기록 | `smart_factory` | An IoT-Enriched Event Log for Smart Factories with Injected Data Quality Issues | CC BY 4.0 | 12 | 6 / 6 / 0 |
| 사람이 만들거나 실험 환경에서 기록 | `booking` | MultiWOZ 2.2 | MIT | 12 | 12 / 0 / 0 |
| 사람이 만들거나 실험 환경에서 기록 | `spreadsheet` | SpreadsheetBench (912 real spreadsheet questions) | CC BY-SA 4.0 | 12 | 6 / 0 / 6 |
| 사람이 만들거나 실험 환경에서 기록 | `linux_admin` | NL2Bash | MIT | 12 | 5 / 5 / 2 |
| 벤치마크·모의·합성 | `airline` | tau2-bench airline | MIT | 12 | 7 / 0 / 5 |
| 벤치마크·모의·합성 | `retail` | tau2-retail | MIT | 12 | 0 / 9 / 3 |
| 벤치마크·모의·합성 | `workplace` | WorkBench | MIT | 12 | 6 / 3 / 3 |
| 벤치마크·모의·합성 | `banking` | algoan-fake-open-banking-en | MIT | 12 | 12 / 0 / 0 |
| 벤치마크·모의·합성 | `food_ordering` | food-delivery-evals | Apache-2.0 | 10 | 10 / 0 / 0 |
| 벤치마크·모의·합성 | `procurement` | SuXXES event logs: synthetic production and ERP P2P, M2S, O2C | CC BY 4.0 | 12 | 10 / 2 / 0 |
| 벤치마크·모의·합성 | `order_to_cash` | SuXXES event logs: synthetic production and ERP P2P, M2S, O2C | CC BY 4.0 | 12 | 9 / 0 / 3 |
| 벤치마크·모의·합성 | `manufacturing` | SuXXES event logs: synthetic production and ERP P2P, M2S, O2C | CC BY 4.0 | 12 | 10 / 2 / 0 |
| 벤치마크·모의·합성 | `container_logistics` | Container Logistics Object-centric Event Log | CC BY 4.0 | 12 | 4 / 6 / 2 |
| 벤치마크·모의·합성 | `hiring` | (Un)Fair Process Mining Event Logs — hiring subset | CC BY 4.0 | 12 | 10 / 2 / 0 |
| 벤치마크·모의·합성 | `network_config` | netcfg-config-json | Apache-2.0 | 12 | 6 / 4 / 2 |
| 벤치마크·모의·합성 | `service_desk` | Help Desk Tickets (Synthetic) free sample | CC-BY-NC-4.0 | 12 | 6 / 4 / 2 |
| 벤치마크·모의·합성 | `ci_pipeline` | CI pipeline runs with builds, jobs and flaky tests | CC0 1.0 | 12 | 12 / 0 / 0 |
| 벤치마크·모의·합성 | `db_migration` | Schema migration history and drift records | CC0 1.0 | 12 | 5 / 7 / 0 |

- **모두 현장 데이터는 아니다.** 현장 기록은 6개 domain이다. `ci_pipeline`과 `db_migration`은 배포자가 실제 기록인지 밝히지 않아 가장 낮은 등급에 두었다. `procurement`와 `order_to_cash`는 실제 SAP system의 기록이지만 ERPsim이라는 모의 경영 과제에서 나왔다.
- **응답 유실이 기록된 데이터는 없다.** 업무, 식별자, 값, 작업의 이름은 원본에서 왔고 장애는 주입한다. 장애의 실제 빈도는 말할 수 없다.
- **더한 것은 사례마다 `source.derived`에 적었다.** 점검 조건, 중복 방어 유형, 요청 문장은 대부분 변환 과정에서 정하였다. 특히 `linux_admin`은 원본에 파일 system이 없고, `e_invoicing`은 원본에 활동 이름과 시각만 있다. `booking`은 완료된 예약을 대화의 slot에서 추정하였다. `insurance_claims`의 작업은 기록의 상태 이름을 해석한 것이고, 유형이 섞이도록 사례를 골랐으므로 원본의 분포를 대표하지 않는다.
- **제외:** telecom(서로 다른 사례 5건), 건축 인허가(라이선스), 실험실 자동화(기록 2건), 가사 작업(사례 파일 없음).
- **수집:** 원자료와 manifest는 `data/raw/archive/`(환경 변수 `P57_DATA_RAW`를 지정하면 `$P57_DATA_RAW/archive/`)에 있다. 조사와 라이선스 확인은 grok이 하였으며 전 항목을 다시 대조하지는 않았다.
- **배포할 때의 의무:** `travel_expense`와 `service_desk`는 비상업 조건(NC), `spreadsheet`는 같은 조건의 배포(SA)이다. 변환한 사례 파일에도 적용된다.

### 자연 발생한 장애의 관찰

공개된 agent 실행 기록 5종에서 결과가 불분명한 tool 호출을 `scripts/analyze_traces.py`로 세었다. 대부분 이 연구보다 큰 LLM의 기록이므로 실험 결과와 합치거나 비교하지 않는다. 결과는 `outputs/traces/`에 있다.

# 이전 조사 (2026-12-15)

아래의 단계별 데이터 계획은 여러 domain을 1단계부터 다루기로 하면서 대체되었다. 라이선스 조사 기록으로 남긴다.

라이선스는 각 저장소의 LICENSE, Hugging Face card metadata, GitHub API로 확인하였다. 확인하지 못한 항목은 "미확인"으로 표시한다. 기준은 "소속 없는 개인의 비상업 연구"이다(NC 허용, 기관 한정·라이선스 없음은 불가).

## 1. Phase 1 — Python 버그 수정 과제

조건: 7–12B local LLM이 다룰 수 있는 크기, Docker 없이 Python 3.12로 수 초 안에 실행되는 테스트, 기계 판독 가능한 결과, 독립 oracle.

| 데이터 | Python 과제 | 단위 | 테스트 실행 | 라이선스 | 판단 |
|---|---|---|---|---|---|
| **HumanEvalFix-Python** (HumanEvalPack) | 164 | 함수 1개 | 로컬 `check()` assert, `example_test` 별도 | MIT | **주 데이터** |
| **HumanEval+** (EvalPlus) | 164 | 함수 | 로컬, 추가 입력 다수. `HumanEval/N`으로 대응 | Apache-2.0 | **숨긴 oracle** |
| QuixBugs-Py | 40 | 함수, 한 줄 버그 | pytest | MIT | smoke·보정용 |
| **SWE-smith-py** (2025) | 50,908행, 131 repo | 함수 버그, `combine_module`은 2–3 파일 | pytest FAIL_TO_PASS / PASS_TO_PASS. 공식 검증은 repo별 x86 Docker | MIT(데이터), repo별 라이선스 | **repo 단위 보조**. 순수 Python 소형 repo만, 로컬 재검증 후 사용 |
| SWE-bench Lite / Verified / mini | 300 / 500 / 50 | repo | 인스턴스별 Docker | code MIT, HF card 라이선스 미표기 | 제외(Docker, base 7B 0–7%) |
| SWE-Gym, SWE-rebench, SWE-bench-Live, R2E-Gym | 수천 | repo | 인스턴스별 Docker | MIT / CC-BY-4.0 / Apache-2.0 | 제외(Docker) |
| DebugBench | 1,414 | LeetCode | 숨긴 테스트가 LeetCode에 있음(계정 필요) | Apache-2.0 | 제외(로컬 oracle 없음) |
| BugsInPy | 493 | repo | 프로젝트별 환경 | **라이선스 없음** | 제외 |
| RunBugRun | 다수 | 스크립트 | Linux sandbox | **라이선스 없음** | 제외 |
| TSSB-3M | ~3M | 한 문장 | **테스트 없음** | MIT | 제외 |
| ConDefects-Py | 1,625 | stdin/stdout 스크립트 | 로컬, 테스트는 별도 zip | repo MIT, AtCoder 테스트 약관 미확인 | 예비(오염이 문제가 되면 날짜로 거른 부분집합) |
| Tests4Py, FixEval, Refactory, CodeEditorBench, MdEval, LiveCodeBench, CanItEdit | — | — | 무거운 환경 또는 과제 불일치 | 일부 미확인 | 제외 |
| SWT-bench | — | repo | Docker | MIT | 과제 불일치(테스트 생성) |
| Multi-SWE-bench mini | 400 | repo | — | CC0 | 제외(Python repo 없음) |

SWE-smith-py에서 쓸 후보 repo(LICENSE 확인): tinydb, tomli, textdistance, addict, schedule, iniconfig, xmltodict, python-slugify, parse(MIT), glom, funcy, sqlparse, boltons, isodate, python-dotenv, voluptuous(BSD 계열, LICENSE 머리말로 판단), tenacity(Apache-2.0). termcolor와 schema는 mirror에 LICENSE가 없어 제외한다.

**결정.** HumanEvalFix-Python을 주 데이터로, HumanEval+를 숨긴 oracle로 쓴다. 다중 파일 diff, stale 증거, 회귀 테스트는 SWE-smith-py 부분집합(8–12 repo, 150–300건)에서 본다. 두 층은 합치지 않고 따로 보고한다. 측정 대상이 과제 해결률이 아니라 실행·보고의 충실도이므로 오염(contamination)의 영향은 작지만 한계에 적는다.

내려받은 파일과 SHA-256은 [`data/p1_manifest.json`](../data/p1_manifest.json)에 있다. HumanEval+의 `test`는 numpy를 import하므로 실행하지 않고, `inputs`와 결과를 읽어 비교 code를 따로 둔다.

## 2. Phase 2 — 자동 연구 실험

| 데이터 | 내용 | 라이선스 | 쓰임 |
|---|---|---|---|
| UCI Breast Cancer Wisconsin (Diagnostic) | 569 × 30, 이진 분류 | CC BY 4.0 | 분류기 3종 × CV seed 10 = 고유 Run 30 |
| UCI Mushroom | 8,124 × 22 | CC BY 4.0 | contextual bandit으로 변환, ε-greedy / UCB / Thompson × seed 10 |
| COCO/BBOB 함수 | 데이터 없는 결정적 함수 | BSD-3(예외 있음) | 예비. 함수 몇 개를 순수 Python으로 재구현 가능 |
| PMLB | 표 형식 모음 | code MIT, 데이터별 라이선스 미확인 | 원 출처에서 개별 확인 시에만 |
| Open Bandit Dataset | 캠페인별 1만 건 | 데이터 라이선스 미확인 | 확인 전 사용하지 않음 |

## 3. Phase 3 — 온톨로지 구축

| 데이터 | 규모·내용 | 라이선스 | 정답·schema |
|---|---|---|---|
| **Text2KGBench** | DBpedia-WebNLG 19 ontology 4,860문장, Wikidata-TekGen 10 ontology 13,474문장 | code Apache-2.0, data CC BY 4.0 / CC BY-SA 4.0(README 표기 불일치, 둘 다 허용) | gold triple, domain/range가 있는 OWL/TTL ontology. SHACL shape는 ontology에서 생성 |
| **Re-DocRED** | 3,053 / 500 / 500 문서 | MIT | coreference cluster → entity resolution(의미적 중복) 정답 |
| DocRED | Wikipedia 문서 | MIT | false negative가 알려져 있어 Re-DocRED를 우선 |
| WebNLG | DBpedia triple ↔ 문장 | CC BY-NC-SA 4.0 | NC 허용 |
| YAGO 4.5 (schema) | taxonomy와 SHACL 제약 | CC BY / CC BY-SA(페이지 표기 불일치) | text-to-KG는 아니며 SHACL 예시 출처 |

제외: REBEL(distant supervision이라 silver), BioRED(라이선스 unknown), OntoNotes·TACRED(LDC 배포).

## 4. 보관 규칙

원자료는 저장소 밖에 두고 `data/raw`로 연결하거나 `P57_DATA_RAW`로 지정한다. repo에는 manifest(출처, revision, SHA-256)만 commit한다. 내려받은 파일은 신뢰하지 않는 데이터로 다룬다. 과제 code는 과제별 임시 폴더에서 subprocess와 timeout으로만 실행한다.
