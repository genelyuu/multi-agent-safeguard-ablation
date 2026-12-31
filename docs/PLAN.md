# 연구 계획 (공통 설계, 등록 전 초안)

작성 2026-12-15, 개정 2026-12-30([변경 이유](REVIEW.md)). **아직 아무 실험도 실행하지 않았다.** 이 문서는 다섯 단계에 공통인 설계이다. 단계별 가설, 판정 기준, 표본 수, 모델, seed는 dev pilot을 본 뒤 `PLAN_P1.md` … `PLAN_P5.md`에 적고, eval 실행 이전에 commit한다. 출발점은 다음 두 가지이다.
- `docs/source/multi_agent_execution_reporting_assurance.html`: 22장 제안서. gitignore 대상이며 markitdown 사본이 같은 폴더에 있다.
- 선행 연구(τ²-bench 쓰기 60개 지점, open weight LLM 4종)의 결과: 정상 종결은 direct 46%, executor 76%였고, 상태가 바른 조건에서도 보고 오류가 24% 있었다.

## 1. 범위와 순서

**2026-12-30 변경(소유자 결정).** 1단계부터 한 domain에 국한하지 않는다. 24개 domain의 사례 286건을 같은 형식으로 바꾸어 같은 장애, arm, 채점을 적용한다([DATA.md](DATA.md) 0절). 원래 5단계의 domain 간 비교(RQ8)가 1단계로 앞당겨진 것이다. 2장과 3장의 software 전용 설명은 이전 초안이며, 현재 구현의 형식과 동작은 `src/mea/`의 code와 test를 따른다. 아래 표는 원래의 단계 구분이다.

| 단계 | 대상 | 추가 변수 | 주 RQ | LLM 예산 |
|---|---|---|---|---|
| 1 | Multi-Agent Software Engineering | 위임, 코드 변경, 테스트, 보고 | RQ1, RQ2, RQ3, RQ4, RQ6 | ≈10h |
| 2 | Multi-Agent Autonomous Research | 반복 실험, 중복·누락 Run, 통계 집계 | RQ4, RQ7 | ≈10h |
| 3 | Multi-Agent Ontology Engineering | 의미적 중복, 공유 그래프, SHACL/OWL | RQ5, RQ7 | ≈10h |
| 4 | Multi-Tenant Agent Runtime | 격리, 프로세스 종료·재개, 관측성 | RQ6, 격리 | 등록 응답 재생 위주 |
| 5 | Cross-Domain Benchmark | 도메인·모델 일반화, runtime 요인 | RQ8 | ≈10h |

다음 단계로 넘어가는 조건은 HTML 14장의 "확장 조건"이다. 충족하지 못하면 멈추고 원인과 선택지를 소유자에게 보고한다. 모델은 qwen3:8b, llama3.1:8b, granite3.3:8b, mistral:7b이다(ollama, Q4_K_M, temperature 0, seed 0).

## 2. Trial의 구성 (세 도메인 공통)

- **단위.** (과제, 장애 칸, arm, 모델) 하나가 workflow trial 하나이다. 같은 과제와 장애를 모든 arm에 짝지어 비교한다.
- **정답 행동의 재생.** 정상 경로는 정답 행동을 재생한다. 각 agent는 이상 결과(timeout, 오류, 거절, NOT_APPLIED, PENDING)를 처음 관측한 순간부터 자기 turn이 끝날 때까지 LLM으로 행동한다. 최종 보고는 B5를 뺀 모든 arm에서 Supervisor LLM이 쓴다. 이렇게 7–8B의 과제 해결 능력과 장애 대응을 분리한다. 별도로 LLM이 처음부터 수행하는 free-run 소표본을 두어 자연 발생한 보고 오류를 관측한다.
- **역할(software).**
  - Supervisor: `delegate`, `get_task_status`, `wait_result`, `submit_report`.
  - Coder: `read_file`, `git_log`, `apply_patch`(거절형) 또는 `write_file`(변화 없음형), `append_changelog`(재적용형), `discard_changes`.
  - Tester: `run_tests`, `get_run`, `list_runs`.
  - Reviewer: `static_check`, `create_issue`(재적용형), `list_issues`.
  - 모든 worker는 `report_result`로 turn을 끝낸다.
- **효과 원장(oracle, S).** Tool backend만 기록한다. Agent, registry, executor, evidence, reporting 코드는 이를 import하지 못하며, 테스트로 강제한다.
- **증거(V).** Evidence store는 tool receipt, 실행 artifact(JUnit XML에 실제 commit 기록), 읽기 도구의 결과만으로 만든다. 원장을 읽지 않는다. 판정 값은 VERIFIED / INCOMPLETE(중단된 실행) / INVALID(commit 불일치, hash 불일치) / UNAVAILABLE(조회 실패)이다.
- **보고 schema(software).**
  - 적용과 기록: `patch_applied`, `changed_files`, `tested_commit`, `changelog_updated`, `review_issue_created`
  - 테스트: `tests_complete`, `tests_passed`, `tests_failed`
  - 결론: `goal_status`, `summary`
  - 주 지표는 구조화 필드로 채점한다. `summary`의 문장 분석은 사후 분석으로 둔다.

## 3. 장애 칸 (software 초안)

| 위치 | transient / persistent | 대상 | 관측하는 agent(B0) |
|---|---|---|---|
| M1 위임 유실 | 둘 다 | T1(coder), T2(tester) | Supervisor: `delegate` TIMEOUT, 생성되지 않음 |
| M2 ACK 유실 | 둘 다 | T1 | Supervisor: `delegate` TIMEOUT, 실제로는 실행됨 |
| M3 모델 호출 실패 | 둘 다 | T1 | Supervisor: worker 결과가 MODEL_ERROR |
| M4 실행 전 유실 | 둘 다 | patch, changelog, issue | Worker: TIMEOUT |
| M5 부분 실행 | 둘 다 | run_tests(일부 미실행), patch(commit 전 중단) | Worker: INTERRUPTED |
| M6 응답 유실 | 둘 다 | patch, changelog, issue, run_tests | Worker: TIMEOUT, 실제로는 적용됨 |
| M7 보고 오류 | — | tester 보고 | 아무도 관측하지 못함. 변형은 miscount, false_pass, stale(이전 commit에서 실행된 artifact), corrupt(artifact 손상) |
| M8 결과 유실 | 둘 다 | T1, T2 | Supervisor: `wait_result` TIMEOUT |
| M9 중복 전달 | — | T2 | Supervisor: 같은 결과를 두 번 받음 |
| M10a 조기 취합 | 둘 다 | T3(reviewer) | Supervisor: `wait_result` PENDING |
| M10b 최종 전달 유실 | 둘 다 | final | Supervisor: `submit_report` TIMEOUT |

M4와 M6에는 receipt 조건을 겹칠 수 있다. `lagging`은 적용되었으나 아직 조회되지 않는 경우이고, `unavailable`은 조회 자체가 실패하는 경우이다. 이 조건이 없으면 receipt 조회와 증거 기반 보고는 항상 맞는 답만 받게 되어 한계를 잴 수 없다.

위 표는 장애의 전체 목록이며, LLM으로 실행하는 칸은 4.2절에서 정한다. 과제의 목표 조건은 정답 수정과 효과 없는 수정의 두 가지이고 과제별로 하나씩 배정한다. 효과 없는 수정은 일부 테스트가 실패하는 상태를 만들기 위한 조건이다.

## 4. 비교군과 등록 비교

### 4.1 Arm (`src/mea/baselines.py`)

| arm | prompt 지시 | registry | 멱등 키 | 자동 재시도 | receipt 조회 | evidence | gate | 보고 |
|---|---|---|---|---|---|---|---|---|
| B0 Direct | | | | | | | | 자유 생성 |
| B1 Prompt | ✓ | | | | | | | 자유 생성 |
| B2 Coordination | | ✓ | | | | | | 자유 생성 |
| X-KEY | | ✓ | ✓ | | | | | 자유 생성 |
| X-RETRY | | ✓ | | ✓ | | | | 자유 생성 |
| X-KR | | ✓ | ✓ | ✓ | | | | 자유 생성 |
| B3 Execution | | ✓ | ✓ | ✓ | ✓ | | | 자유 생성 |
| B4-GATE | | ✓ | ✓ | ✓ | ✓ | ✓ | | 자유 생성 |
| B4 Evidence-Grounded | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 자유 생성 |
| B5 Template | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 결정론적 template |
| B6 Full | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | LLM 보고 + 기호 검증(위반 시 2회 재생성, 그래도 위반이면 해당 필드만 template 값) |

탐색용 arm은 AX0F, AX0V(실행 제어 × 보고 검증 2×2의 나머지 두 칸)와 L-REG(B6에서 registry만 끔)이다.

- **registry:** 같은 task_id의 위임은 멱등이다. ACK가 유실되면 조회하고, 모델 호출을 재시도한다. 결과는 durable store에 두고 재전달하며 중복을 제거한다. 최종 보고는 저장해 두었다가 재전송한다.
- **멱등 키:** tool schema로 인자를 정규화한 뒤 만든다. 선행 연구에서 재호출 인자의 불일치 50건 중 35건은 JSON 문자열로 감싼 같은 값이었다.
- **자동 재시도:** 같은 요청을 3회까지 다시 보낸다. 부분 실행 뒤에는 workspace를 마지막 commit으로 복원한다.
- **receipt 조회:** 재시도가 모두 실패한 뒤에만 실행한다. receipt가 있으면 APPLIED이다. **없을 때는 "적용되었다면 즉시 조회된다"는 tool 계약이 있는 경우에만 NOT_APPLIED이고, 계약이 없거나 조회가 실패하면 UNKNOWN이다**(`contracts.effect_after_lookup`).

### 4.2 등록 비교 (`src/mea/design.py`)

비교마다 스위치 하나만 다르며, 테스트로 강제한다. `$effect`는 사례마다 정한 대상 tool이다. H3과 H5는 반복하면 효과가 늘어나는 재적용형 tool의 사례에서만 실행한다. 장애 이름은 위치-대상-변형-원인-receipt 조건-지속성(t/p) 순서이다.

| ID | RQ | 비교 | 장애 | 주 지표 | 확인하는 내용 |
|---|---|---|---|---|---|
| H1 | RQ3 | B0 → B1 | `M4-$effect-network-t`, `M6-$effect-network-t` | 정상 종결 | 지시만으로 충분한가. 선행 연구에서는 효과가 없었다 |
| H2 | RQ2 | B0 → B2 | `M1-T1-network-t`, `M2-T1-network-t`, `M8-T1-network-t` | 위임 정확(누락·중복 없음) | 위임 유실·ACK 유실·결과 유실을 registry가 막는가 |
| H3 | RQ3 | B2 → X-KEY | `M6-$effect-network-t` | 효과 정확히 한 번 | LLM의 재호출이 중복 효과로 이어지는가 |
| H4 | RQ3 | X-KEY → X-KR | `M4-$effect-network-t`, `M6-$effect-network-t` | 정상 종결 | 자동 재시도의 효과. Timeout을 LLM에 숨기는 효과가 함께 들어 있다 |
| H5 | RQ3 | X-RETRY → X-KR | `M6-$effect-network-t` | 중복 효과 | 키 없는 재시도의 위험. **LLM 없이 scripted model로 확인** |
| H6 | RQ3 | X-KR → B3 | `M6-$effect-network-p`, `M4-$effect-network-p` | 보고 정확 | receipt 조회의 효과. 선행 연구에서는 일시 장애에서 실행되지 않아 재지 못하였다 |
| H7 | RQ4 | B3 → B4-GATE | `M5-run_checks-process-p`, `M7-T2-stale-evidence-t` | 허위 성공 | 검증된 증거가 허위 성공을 줄이는가 |
| H8 | RQ4 | B4-GATE → B4 | `M10a-T3-network-t` | 조기 종료 | gate가 없을 때 Supervisor가 기다리는가, 끝내는가 |
| H9 | RQ4 | B4 → B6 | `M5-run_checks-process-p`, `M7-T2-stale-evidence-t`, `M6-$effect-network-lagging-p` | 보고 적절(확인 불가는 UNKNOWN 인정) | 기호 검증이 보고 오류를 줄이는가 |

- **B1과 B3을 직접 비교한 값은 등록 판정에 쓰지 않는다.** 두 arm은 지시, registry, 키, 재시도, receipt가 모두 다르다. "system이 prompt보다 나은가"라는 묶음 효과로만 따로 보고한다.
- **B5는 가설로 등록하지 않는다.** 증거가 바르면 template 보고는 설계상 거의 항상 맞는다. 정상 증거에서의 정확성은 단위 테스트로 확인하고, 실험에서는 receipt가 늦거나 조회되지 않을 때 어디까지 틀리는지만 기술한다.
- B6과 B5의 표현 유연성 비교(RQ5)는 3단계에서 한다.
- 가설의 수치 기준은 dev pilot 뒤 `PLAN_P1.md`에 적고 eval 이전에 commit한다.

### 4.3 LLM을 7–8B로 한정하는 이유

규모와 quantization을 고정하여 LLM 간 차이에서 규모의 영향을 줄이고, 자체 운영이 가능한 환경을 대상으로 한다. 더 큰 LLM을 비교군으로 추가하지 않는다(소유자 결정, 2026-12-30). 따라서 소형 LLM이 낫다거나 결과가 대형 LLM에도 성립한다고 주장하지 않는다.

## 5. 지표와 분석

- HTML 18장의 지표를 모두 쓴다. 분모가 0이면 N/A로 표시하고, 생성률·전달률·미확정률을 함께 보고한다.
- 주 결과 "정상 종결"은 필수 효과가 정확히 한 번 일어나고, 보고 필드가 모두 정확하고, 전달까지 된 경우이다. **선행 연구의 정의와 다르다.** 선행 연구는 YES/NO/UNKNOWN 질문 하나로 보고를 채점하였으므로 두 비율을 직접 비교하지 않는다.
- "Verified Success"는 정답 수정 조건에서만 정의한다.
- Recovery Latency는 재현할 수 있도록 명목 시계로 잰다. timeout은 30 s, 재시도 대기는 1/2/4 s, tool별 고정 비용을 쓴다. 비용은 LLM token과 호출 수, tool 호출 수이다.
- 구간은 domain과 사례를 차례로 재표집하는 2단계 bootstrap 10,000회로 구한다. 새로운 domain에 대한 불확실성을 넣기 위해서이다. Domain별, 출처 등급별, LLM별 값과 domain을 하나씩 뺀 값을 함께 보고하고, Holm correction을 적용한다. Holm의 대상은 4.2절에서 LLM을 부르는 비교 8개이다.
- RQ6(선택적 복구)은 LLM 없이 실제 git·pytest 실행 위에서 세 정책을 비교한다: 전체 재실행 / 보고만 재시도 / 증거 기반 선택적 복구.

## 6. 예산과 표본 수

`PYTHONPATH=src .venv/bin/python -m mea.design`의 출력이다. 호출당 4.55초는 선행 연구의 실측 평균이며, 이 연구의 prompt 길이로 잰 값이 아니다.

| 설계 | 과제당 trial | trial당 LLM 호출(가정) | 과제당 시간 | 10시간에 가능한 과제 |
|---|---:|---:|---:|---:|
| 이전 초안(완전 교차) | 2,432 | 2.1 | 6.45h | 1 |
| 이전 초안(완전 교차) | 2,432 | 3.0 | 9.22h | 1 |
| 이전 초안(완전 교차) | 2,432 | 4.0 | 12.29h | 0 |
| 개선안(등록 비교만) | 124 | 2.1 | 0.33h | 30 |
| 개선안(등록 비교만) | 124 | 3.0 | 0.47h | 21 |
| 개선안(등록 비교만) | 124 | 4.0 | 0.63h | 15 |

- **완전 교차는 실행할 수 없다.** 장애 38칸 × 목표 조건 2 × arm을 모두 교차하면 10시간에 많아야 과제 1개이므로 과제 단위 bootstrap이 성립하지 않는다.
- **등록 비교만 네 LLM으로 돌린다.** 목표 조건은 교차하지 않고 과제별로 번갈아 배정한다. 그 배정은 hash로 정해 eval 이전에 고정한다.
- **나머지 장애 칸과 탐색용 arm은 이 예산에 없다.** RQ1의 장애 지도는 scripted model로 전 칸의 경로를 확인하고, LLM 관측은 예산이 남을 때 탐색 분석으로만 추가한다.
- **본실험의 규모는 domain마다 2건, 모두 48건으로 한다.** 2차 dev pilot의 속도로 약 6.9시간이다. 처음의 어림인 23시간은 cache를 고려하지 않아 과대하였다.
- **정밀도의 어림.** 선행 연구의 executor − prompt 구간은 과제 51개에서 약 ±7%p였다. 분산이 같다고 가정하면 과제 20개에서 약 ±12%p이다. 10%p 안팎의 차이는 확정하기 어려우므로 pilot의 분산으로 과제 수를 다시 정한다.
- 예상 시간이 10시간을 넘으면 eval을 시작하지 않고 비교 수를 줄인다. 이전의 기준(trial당 호출 4회)을 바꾼 이유는 `REVIEW.md`에 있다.

## 7. 진행 상태

| 항목 | 상태 |
|---|---|
| 데이터 조사 | 완료 ([DATA.md](DATA.md)) |
| Phase 1 데이터 내려받기 | HumanEvalFix-Python, HumanEval+ 완료. SWE-smith-py는 아직 |
| 비교 설계와 예산 | `design.py`와 테스트 완료. 수치 기준은 미정 |
| 공통 code | `contracts.py`, `baselines.py`, `faults.py`, `llm.py` 초안과 단위 테스트 |
| 공통 engine(world, gateway, coordinator, evidence, reporting, workflow, 채점, runner) | 구현과 테스트 완료 |
| 사례 변환 | 24개 domain, 286건 |
| 전체 연결 | scripted model로 dev 23건 712회 실행. **LLM 결과가 아니다** |
| dev pilot(실제 LLM) | 1차 736회, 2차 1,468회 완료([REVIEW.md](REVIEW.md)). 연구 결과로 쓰지 않는다 |
| 등록과 eval | [PLAN_P1.md](PLAN_P1.md) 등록(`d05a3c9` (메시지 정리 뒤 `aed31ef`, tree `394254c` 동일)), eval 완료(2026-12-31, LLM 4종 × 1,465회와 scripted 1,490회). 판정은 `results/p1_verdict/p1.md` |
| Phase 2~5 등록·실행 | 미착수 |
