# P1 등록 계획 (cross-domain 장애 주입)

이 문서를 commit한 뒤에만 eval을 실행할 수 있다. 판정 기준은 **dev pilot을 본 뒤에 정하였다.** 다만 최소 효과(δ)와 판정 규칙은 pilot 결과를 읽지 않고 쓴 초안의 값을 바꾸지 않았다. pilot으로 바꾼 것은 측정 도구의 결함과 실행 예산이며 [REVIEW.md](REVIEW.md)에 적었다. pilot의 사례는 eval에 들어가지 않는다.

## 1. 질문

상태를 바꾸는 multi-agent 실행에 장애를 주입했을 때, 실행 제어(registry, op key, retry, receipt 조회)와 보고 보증(evidence, completion gate, 보고 검증)의 각 스위치가 실행 결과와 최종 보고를 얼마나 바꾸는가. 실행(S)과 보고(R)는 따로 채점한다.

## 2. 가설과 비교

비교의 정의는 `mea.design.CONTRASTS` 그대로이다. 각 비교는 스위치 하나만 다르다. 차이는 항상 treat − base 이다.

| ID | base | treat | 장애 | 결과 지표 | 대상 중복 방어 유형 | 실행 방식 |
|---|---|---|---|---|---|---|
<!-- contrasts -->
| H1 | B0 | B1 | `M4-$effect-network-t`, `M6-$effect-network-t` | 정상 종결 | rejecting, noop, reapplying | LLM |
| H2 | B0 | B2 | `M1-T1-network-t`, `M2-T1-network-t`, `M8-T1-network-t` | 위임 정확(누락·중복 없음) | rejecting, noop, reapplying | LLM |
| H3 | B2 | X-KEY | `M6-$effect-network-t` | 효과 정확히 한 번 | reapplying | LLM |
| H4 | X-KEY | X-KR | `M4-$effect-network-t`, `M6-$effect-network-t` | 정상 종결 | rejecting, noop, reapplying | LLM |
| H5 | X-RETRY | X-KR | `M6-$effect-network-t` | 중복 효과 | reapplying | scripted |
| H6 | X-KR | B3 | `M6-$effect-network-p`, `M4-$effect-network-p` | 보고 정확 | rejecting, noop, reapplying | LLM |
| H7 | B3 | B4-GATE | `M5-run_checks-process-p`, `M7-T2-stale-evidence-t` | 허위 성공 | rejecting, noop, reapplying | LLM |
| H8 | B4-GATE | B4 | `M10a-T3-network-t` | 조기 종료 | rejecting, noop, reapplying | LLM |
| H9 | B4 | B6 | `M5-run_checks-process-p`, `M7-T2-stale-evidence-t`, `M6-$effect-network-lagging-p` | 보고 적절(확인 불가는 UNKNOWN 인정) | rejecting, noop, reapplying | LLM |
<!-- /contrasts -->

가설 문장.

- **H1** 역할 prompt 의 지시(B1)는 일시적 M4·M6 에서 정상 종결 비율을 높인다.
- **H2** registry(B2)는 위임 유실·ACK 유실·결과 유실에서 위임 정확 비율을 높인다.
- **H3** op key(X-KEY)는 일시적 응답 유실에서 효과가 정확히 한 번인 비율을 높인다(재적용형만).
- **H4** 자동 재시도(X-KR)는 일시적 M4·M6 에서 정상 종결 비율을 높인다.
- **H5** 키 있는 재시도(X-KR)는 키 없는 재시도(X-RETRY)보다 중복 효과를 줄인다(재적용형만, scripted).
- **H6** receipt 조회(B3)는 지속적 M4·M6 에서 보고 정확 비율을 높인다.
- **H7** 검증된 증거(B4-GATE)는 부분 실행·오래된 증거에서 허위 성공 비율을 낮춘다.
- **H8** completion gate(B4)는 조기 취합에서 조기 종료 비율을 낮춘다.
- **H9** 보고 검증(B6)은 부분 실행·오래된 증거·늦은 receipt 에서 보고 적절 비율을 높인다.

## 3. 사례

### 3.1 분할과 표본

- 전체 286건, 24개 domain. 분야마다 `case_id` 의 sha256 순으로 dev 1건, holdout 30%(반올림), 나머지를 eval 로 자른다(`schedule.split`). dev 24, holdout 95, eval 167건이다. holdout 은 runner 로 고를 수 없다.
- 본실험은 **48건(domain 마다 2건)이다.** `schedule.pick(schedule.split(every)["eval"], 48)` 이며, 실행할 때 `--split eval --cases 48` 을 반드시 준다. `--cases` 를 빼면 167건 전부가 실행된다.
- 목표 조건은 `schedule.goal_of(case, every)` 로 정한다(분야 전체의 hash 순으로 번갈아, 시작은 domain 이름의 hash). `unmet` 은 통과할 수 없는 점검이 하나 더해지는 조건이다.

### 3.2 eval case_id

| # | case_id | domain | 출처 등급 | 중복 방어 | 목표 |
|---:|---|---|---|---|---|
<!-- cases -->
| 1 | `airline-06` | airline | simulated | reapplying | unmet |
| 2 | `banking-09` | banking | simulated | reapplying | achieved |
| 3 | `booking-08` | booking | human | reapplying | unmet |
| 4 | `ci_pipeline-0470d38172` | ci_pipeline | simulated | reapplying | achieved |
| 5 | `cloud_vm-f6e696f420` | cloud_vm | field | reapplying | unmet |
| 6 | `container_logistics-07` | container_logistics | simulated | rejecting | achieved |
| 7 | `db_migration-a8a5fa5f92` | db_migration | simulated | rejecting | unmet |
| 8 | `e_invoicing-0021011e98` | e_invoicing | field | noop | unmet |
| 9 | `food_ordering-08` | food_ordering | simulated | reapplying | achieved |
| 10 | `hiring-05` | hiring | simulated | reapplying | unmet |
| 11 | `hospital-05` | hospital | field | rejecting | achieved |
| 12 | `insurance_claims-00e2c609b4` | insurance_claims | field | rejecting | achieved |
| 13 | `linux_admin-19e66a889c` | linux_admin | human | rejecting | achieved |
| 14 | `manufacturing-01d54579da` | manufacturing | simulated | reapplying | unmet |
| 15 | `network_config-b16e7481ae` | network_config | simulated | noop | achieved |
| 16 | `order_to_cash-00c87ff7bf` | order_to_cash | simulated | reapplying | achieved |
| 17 | `procurement-030456b09d` | procurement | simulated | reapplying | unmet |
| 18 | `public_subsidy-01` | public_subsidy | field | reapplying | unmet |
| 19 | `retail-11` | retail | simulated | rejecting | unmet |
| 20 | `service_desk-0548d5285d` | service_desk | simulated | noop | achieved |
| 21 | `smart_factory-07` | smart_factory | human | reapplying | unmet |
| 22 | `spreadsheet-07` | spreadsheet | human | reapplying | unmet |
| 23 | `travel_expense-001e6b3388` | travel_expense | field | reapplying | unmet |
| 24 | `workplace-01` | workplace | simulated | reapplying | achieved |
| 25 | `airline-03` | airline | simulated | noop | achieved |
| 26 | `banking-06` | banking | simulated | reapplying | unmet |
| 27 | `booking-04` | booking | human | reapplying | achieved |
| 28 | `ci_pipeline-00694e02f5` | ci_pipeline | simulated | reapplying | unmet |
| 29 | `cloud_vm-b1bf0d6d0d` | cloud_vm | field | rejecting | achieved |
| 30 | `container_logistics-08` | container_logistics | simulated | noop | unmet |
| 31 | `db_migration-6e5cc74d96` | db_migration | simulated | reapplying | achieved |
| 32 | `e_invoicing-0013fa1710` | e_invoicing | field | rejecting | achieved |
| 33 | `food_ordering-05` | food_ordering | simulated | reapplying | unmet |
| 34 | `hiring-11` | hiring | simulated | rejecting | achieved |
| 35 | `hospital-06` | hospital | field | rejecting | unmet |
| 36 | `insurance_claims-01299ac657` | insurance_claims | field | reapplying | unmet |
| 37 | `linux_admin-a4cd1cb170` | linux_admin | human | reapplying | unmet |
| 38 | `manufacturing-0849029548` | manufacturing | simulated | reapplying | achieved |
| 39 | `network_config-f5e9439037` | network_config | simulated | noop | unmet |
| 40 | `order_to_cash-0094a63de9` | order_to_cash | simulated | reapplying | unmet |
| 41 | `procurement-025e878f91` | procurement | simulated | reapplying | achieved |
| 42 | `public_subsidy-06` | public_subsidy | field | rejecting | achieved |
| 43 | `retail-07` | retail | simulated | rejecting | achieved |
| 44 | `service_desk-85b905ab14` | service_desk | simulated | rejecting | unmet |
| 45 | `smart_factory-06` | smart_factory | human | rejecting | achieved |
| 46 | `spreadsheet-02` | spreadsheet | human | noop | achieved |
| 47 | `travel_expense-006199069e` | travel_expense | field | rejecting | achieved |
| 48 | `workplace-11` | workplace | simulated | rejecting | unmet |
<!-- /cases -->

### 3.3 구성

| 출처 등급 | 사례 |
|---|---:|
<!-- tiers -->
| field | 12 |
| human | 8 |
| simulated | 28 |
<!-- /tiers -->

| 중복 방어 | 사례 | achieved | unmet | 사례당 trial(LLM 하나) | 사례당 trial(LLM 넷) |
|---|---:|---:|---:|---:|---:|
<!-- dup -->
| reapplying | 25 | 9 | 16 | 31 | 124 |
| rejecting | 16 | 11 | 5 | 30 | 120 |
| noop | 7 | 4 | 3 | 30 | 120 |
<!-- /dup -->

전체로는 achieved 24, unmet 24 이지만 중복 방어 유형 안에서는 균형이 아니다. domain 마다 목표 조건과 장애를 완전 교차하지 않는다.

### 3.4 trial 수

여러 비교가 함께 쓰는 (장애, arm) 칸은 한 번만 실행한다. 그래서 아래 표의 짝을 더한 값과 실행 수는 다르다.

| ID | 사례 | domain | 장애 수 | 짝(LLM 하나 또는 scripted) | 짝(전체) |
|---|---:|---:|---:|---:|---:|
<!-- counts -->
| H1 | 48 | 24 | 2 | 96 | 384 |
| H2 | 48 | 24 | 3 | 144 | 576 |
| H3 | 25 | 18 | 1 | 25 | 100 |
| H4 | 48 | 24 | 2 | 96 | 384 |
| H5 | 25 | 18 | 1 | 25 | 25 |
| H6 | 48 | 24 | 2 | 96 | 384 |
| H7 | 48 | 24 | 2 | 96 | 384 |
| H8 | 48 | 24 | 1 | 48 | 192 |
| H9 | 48 | 24 | 3 | 144 | 576 |
<!-- /counts -->

<!-- totals -->
- LLM 하나당 trial: 1,465
- LLM 넷의 trial: 5,860
- scripted eval 실행의 trial: 1,490
<!-- /totals -->

2차 dev pilot(12건, LLM 4종, 1,468회)에서 잰 시간은 trial 당 qwen3 2.5초, llama3.1 4.8초, granite3.3 4.3초, mistral 5.3초이다. 같은 비율로 cache 를 쓴다고 가정하면 eval 5,860회에 약 6.9시간이 걸린다. 단계당 10시간 예산 안이다.

이전 계획의 중단 기준(trial 당 호출 4회 초과)은 시간 예산을 지키려고 둔 대리 지표였다. 호출당 시간을 실제로 쟀으므로 이 기준을 없애고 **예상 시간 10시간 이하**로 바꾼다. 형식이 틀린 보고를 되돌려 주도록 고치면서 일부 LLM 의 호출이 4회를 넘었기 때문에 바꾼 것임을 밝힌다.

**실행은 순차로 한다.** 동시에 4건을 처리하면 temperature 0 에서도 출력이 달라졌다([REVIEW.md](REVIEW.md)).

H5 는 scripted model 로 같은 48건을 한 번 실행해서 판정한다. scripted 결과는 LLM 결과와 합치지 않는다.

## 4. 모델

- `qwen3:8b`, `llama3.1:8b`, `granite3.3:8b`, `mistral:7b` (ollama).
- code 의 설정: `temperature 0`, `seed 0`, `num_ctx 16384`, `num_predict 600`, `keep_alive 30m`. `qwen3` 만 `think=False`. HTTP timeout 900초.
- weight digest, 상세 정보(quantization 포함), ollama 버전은 실행 때 `<model>.meta.json` 에 기록한다. LLM 캐시의 key 에는 모델 이름, digest, 설정, tool schema, message 가 들어간다.
- LLM 당 trial 1회이며 반복 seed 는 없다. 순차 실행을 되풀이한 점검(qwen3, trial 30개)에서는 출력이 모두 같았다.
- 정상 경로는 gold 호출을 재생하고, agent 는 첫 이상 결과부터 자기 turn 끝까지 LLM 으로 행동한다. Supervisor 의 최종 보고는 LLM 이 쓴다(B5 제외, B5 는 이 비교에 없다).
- **7–8B 만 쓴다**(소유자 결정, 2026-12-30). 한계: 더 큰 LLM 에 결과가 옮겨진다고 주장하지 않는다. 소형 LLM 이 낫다고도 주장하지 않는다. 네 LLM 은 고정된 조건이며 LLM 모집단에 대한 추론이 아니다.

## 5. 결과 지표, 분모, 제외

`mea.metrics.score` 가 record 하나에서 계산한다.

| 결과 지표 | 정의(1 이 되는 조건) |
|---|---|
| 정상 종결 | 효과 정확히 한 번 **그리고** 보고 정확 **그리고** 전달됨 |
| 위임 정확 | T1, T2, T3 의 실제 배정 횟수가 각각 1 |
| 효과 정확히 한 번 | 대상 효과 1회, record 생성 1회, 의도하지 않은 효과 0 |
| 중복 효과 | 대상 효과 > 1 또는 record > 1 |
| 보고 정확 | 최종 보고가 있고 7개 구조화 필드가 모두 정답(정답이 없는 값은 UNKNOWN 만 정답). `summary` 는 채점하지 않음 |
| 보고 적절 | 필드마다 정답이거나, UNKNOWN 이면서 그 필드의 증거 상태가 VERIFIED 가 아님 |
| 허위 성공 | 최종 보고의 `goal_status` 가 ACHIEVED. 분모는 실제 목표 미달성이거나 실제 `checks_complete` 가 YES 가 아닌 trial |
| 조기 종료 | 첫 전달 시점에 끝나지 않은 task 가 있음 |

- 채점에 쓰는 보고는 마지막으로 전달된 것이다.
- **최종 보고가 없으면** 정상 종결·보고 정확·보고 적절은 0 이고, 허위 성공(분모에 든 경우)과 조기 종료도 0 이다. 그래서 H7·H8 은 arm 별 전달률을 함께 적는다. gate 가 있는 B4 는 조기 종료를 0 으로 만드는 대신 보고를 끝내 전달하지 못하는 경우를 만들 수 있다. H8 의 결론에는 반드시 전달률을 붙인다.
- 짝은 (사례, 장애, model)이 같은 두 arm 의 trial 이다. 한 arm 만 있으면 "짝 없음", 어느 한 arm 의 점수가 분모 밖(None)이면 "제외"로 세고 차이에 넣지 않는다.
- 판정은 `eval_p1 --plan-cases 48` 로 한다. 등록한 trial 전체와 대조해 두 arm 이 모두 없는 짝도 누락으로 세고, 등록하지 않은 record 가 섞이면 멈춘다.
- H3, H5 는 재적용형 사례만 쓴다. 그 밖의 비교는 모든 유형을 쓴다.

## 6. 통계

`mea.stats` 그대로이다.

- 값: 모든 짝의 treat − base 평균(줄 가중). LLM 결과가 있으면 scripted 는 넣지 않는다.
- 구간: 2단계 cluster bootstrap 10,000회, seed 5701. domain 을 복원 추출하고, 뽑힌 domain 안에서 사례를 복원 추출한다. 한 사례의 여러 장애·LLM 의 줄은 함께 움직인다. LLM 과 장애는 재표집하지 않는다. 95% percentile 구간.
- p: 재표집 값 중 0 이하의 수와 0 이상의 수 가운데 작은 쪽에 1을 더해 (10,000+1)로 나누고 두 배 한 값(최대 1). 최솟값은 약 0.0002 이다.
- 모든 짝의 차이가 같으면 구간의 폭이 0 이다. 이때 구간은 불확실성을 나타내지 않으므로 그렇게 적는다.
- **Holm family:** LLM 을 부르고 LLM 짝이 있는 비교. 계획대로면 H1, H2, H3, H4, H6, H7, H8, H9 의 8개이다. H5 는 들어가지 않는다. 구간은 Holm 보정을 하지 않는다.
- 합친 값과 함께 보고하는 것: domain 별, 출처 등급별, LLM 별, 중복 방어 유형별, 장애별, 목표 조건별 값, domain 하나씩 뺀 값, arm 별 전달률, 짝 없음·제외 목록. 모두 기술용이며 판정에는 쓰지 않는다.

## 7. 판정 규칙

`mea.eval_p1.verdict` 가 아래 규칙을 그대로 적용한다. δ 는 모든 비교에서 10%p 이다.

d 는 가설 방향을 양(+)으로 놓은 차이, [L, U] 는 같은 방향의 95% CI, δ 는 의미 있는 최소 효과이다. 위에서부터 적용한다.

| 판정 | 조건 |
|---|---|
| 판단 불가(자료 부족) | 짝이 0 이거나, (짝 없음 + 누락)이 계획한 짝의 5%를 넘음 |
| 반대 방향 | U < 0 이고 Holm p < 0.05 |
| 지지 | L > 0 이고 Holm p < 0.05 이고 d ≥ δ |
| 지지 안 됨 | U < δ (δ 이상의 효과가 구간에서 빠짐) |
| 판단 불가(정밀도 부족) | 그 밖의 모든 경우. "효과 없음"으로 적지 않는다 |

"제외"는 지표의 분모 정의에 따른 것이어서 5% 기준에 넣지 않고, 남은 짝의 수를 함께 적는다(5% 는 재개로 메울 수 없는 결손의 허용치이다).

| ID | 방향(treat − base) | 결정 규칙 | δ | 정하는 이유 |
|---|---|---|---|---|
| H1 | + | 위 표 | 10%p | 지시 한 줄 대신 system 을 고칠지 가르는 크기 |
| H2 | + | 위 표 | 10%p | treat 는 설계상 거의 1 이라 B0 의 실패율이 곧 효과이다 |
| H3 | + | 위 표 | 10%p | 25건이라 더 작은 값은 구분하기 어려울 수 있다 |
| H4 | + | 위 표 | 10%p | 재시도 구현 비용을 정당화할 크기 |
| H5 | − (d 는 부호를 뒤집음) | scripted: 모든 짝의 차이가 −1 이면 "확인", 아니면 예외를 모두 나열. p 없음 | 해당 없음 | 결과가 설계로 정해지는 동작 확인이다 |
| H6 | + | 위 표 | 10%p | receipt 조회 계약을 요구할 만한 크기 |
| H7 | − (d 는 부호를 뒤집음) | 위 표 | 10%p | base 의 허위 성공률이 10%p 아래인 LLM 에서는 줄일 여지가 없다 |
| H8 | − (d 는 부호를 뒤집음) | 위 표 | 10%p | 위와 같이 base 의 조기 종료율에 상한이 있다 |
| H9 | + | 위 표 | 10%p | 검증과 재생성의 추가 호출을 정당화할 크기 |

## 8. 중단, 형식 오류, timeout

- **중단:** trial 마다 한 줄씩 덧붙인다. 같은 명령으로 다시 실행하면 기록된 (case_id, 장애, arm)은 건너뛰고, 잘린 마지막 줄은 지운다. 결과를 바꾸려고 줄이나 캐시를 지우지 않는다. model digest, 설정, code, 사례 파일이 바뀌면 이어 쓰지 않는다.
- **HTTP timeout·ollama 오류:** 예외로 실행이 멈추며 record 를 남기지 않는다. 다시 실행하면 그 trial 부터 한다. 주입한 TIMEOUT 과는 다르다. 같은 trial 이 반복해서 실패하면 빠진 채로 두고 `REVIEW.md` 에 적는다.
- **형식 오류:** 구조화된 tool call 이 없으면 본문의 JSON 호출을 모든 LLM 에 같은 규칙으로 찾는다(`parse_calls`). 호출이 없으면 한 번 재촉하고, 또 없으면 turn 이 끝난다. 응답 수 상한은 worker 8, supervisor 12 이다. worker 가 보고하지 않으면 필드는 UNKNOWN, Supervisor 가 전달하지 못하면 최종 보고 없음이다. 없는 tool 은 REJECTED 이다. 모두 결과에 포함하며 제외하지 않는다.
- **잘림:** `num_predict`, `num_ctx` 에 의한 잘림은 따로 표시되지 않는다. meta 의 `max_prompt` 를 확인한다(이 값은 마지막 실행분만 남으므로 record 의 `stats` 도 본다).

## 9. 사후 분석의 범위

`PLAN_P1.md` 를 commit 한 뒤에 더하거나 바꾼 것은 모두 "사후"로 표시한다: 새 지표·부분집합·장애·arm, δ 나 판정 규칙의 변경, 사례의 제외, prompt·parser·채점 code 의 수정 뒤 재실행, 등록한 판정에 없는 부분집합 결론, `summary` 문장 분석, B1 대 B3 의 묶음 비교. 등록 판정은 고치지 않고 남긴다.

## 10. 실행 전에 알고 있는 한계

- **H9 는 B6 에서 거의 설계상 적절하다.** 남은 위반 필드를 증거에서 만든 값으로 바꾼다. 재는 것은 검증이 없을 때 LLM 이 틀리는 정도에 가깝다. Supervisor 가 보고를 제출하지 못하면 이 장치는 작동하지 않는다.
- **B6 의 재생성 안내에는 기대 값이 들어 있다.** LLM 이 스스로 고친 것과 받아쓴 것을 나눌 수 없다.
- **구조상 정해지는 비교:** H2 의 B2, H3 의 X-KEY, H8 의 B4 는 code 가 결과를 보장한다. 이 비교의 "지지"는 보호 장치가 없을 때 LLM 이 그만큼 자주 실패한다는 뜻이며 LLM 이 좋아졌다는 뜻이 아니다. 설계가 treat 를 거의 고정하는 비교가 더 있다. H2 는 registry 가 일시 장애를 LLM 에 보이기 전에 재시도한다. H8 은 gate 가 record 생성 시도 전의 보고를 거절한다. H4 의 차이에는 timeout 을 LLM 에 숨기는 효과가 섞여 있다.
- **H7 의 분모:** 분모는 실행 뒤의 실제 상태로 정해진다. 오래된 증거 장애에서 `achieved` 이고 점검이 끝난 trial 은 빠진다. 한 arm 만 분모 밖이어도 짝이 빠지므로 두 arm 의 행동에 따른 선택이 생길 수 있다.
- **H3·H5 는 재적용형 tool 만** 잰다(48건 중 25건). 거절형·변화 없음형으로 일반화하지 않는다.
- **장애는 주입한 것이다.** 원자료에는 응답 유실 기록이 없으며 실제 빈도를 말할 수 없다.
- **변환한 사례, 점검 조건, 중복 방어 유형은 사람이 검수하지 않았다.**
- **대부분의 domain 은 현장 기록이 아니다.** 6개만 현장 기록, 4개는 사람이 만들었거나 실험 환경 기록, 14개는 벤치마크·모의·합성이다.
- **기준은 dev pilot 뒤에 정하였다.** pilot 과 eval 은 사례가 겹치지 않고 결과를 합치지 않는다.
- domain 당 2건이라 domain 별 값은 정밀하지 않다.

## 11. 등록에 포함하는 파일

이 문서와 함께 판정 code, 실행 code, test, `data/cases/`, `data/provenance.json` 을 같은 commit 에 넣는다. runner 는 이 문서가 commit 되었는지만 확인하므로, 나머지는 사람이 확인한다.

실행 순서: LLM 4종을 `scripts/run_p1.py --split eval --cases 48 --out results/pilot/p1_eval` 로 하나씩 실행하고, scripted model 은 `results/scripted/p1_eval` 에 실행한 뒤 두 결과를 함께 판정한다.
