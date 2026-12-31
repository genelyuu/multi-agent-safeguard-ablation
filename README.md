# multi-agent-safeguard-ablation

**장애를 주입한 multi-agent LLM 실행에서 보호 장치를 하나씩 더하며, 실제로 일어난 일과 agent가 보고한 일을 따로 채점한다.**

상태를 바꾸는 작업(환불, 예약 변경, 설정 적용 등)을 여러 agent가 나누어 할 때 timeout이나 응답 유실이 생기면, 실제 상태와 최종 보고가 갈라질 수 있다. 이 저장소는 그 차이를 재는 실행 환경과, 보호 장치(registry, 멱등 키, 자동 재시도, receipt 조회, 검증한 증거, completion gate, 보고 검증)를 **하나씩만 바꾼** 등록 비교의 결과를 담는다.

## 요약

<!-- summary -->

평가 사례 48건(domain 24개), LLM 4종으로 등록한 비교 8개 가운데 7개가 지지되었다. 이 중 H2·H3·H8·H9는 결과가 설계로 거의 정해지는 비교이므로 효과로 세지 않고, 아래에는 나머지 효과와 보호 장치의 대가를 적는다.

- **실행 제어.** 멱등 키 위에 자동 재시도를 더하면 일시 장애에서 정상 종결이 +44.8%p(95% CI [+37.2, +52.9]) 늘었다. timeout을 LLM에 숨기는 효과가 섞여 있다.
- **receipt 조회.** 재시도가 모두 실패한 뒤 receipt를 조회하면 지속 장애에서 보고 정확이 +30.5%p(95% CI [+24.5, +36.7]) 늘었다.
- **검증한 증거.** 증거를 tool receipt와 실행 기록으로 검증하면 허위 성공이 24.3%p(95% CI [19.1, 29.3]) 줄었다.
- **보호 장치의 대가.** completion gate는 조기 종료를 막았지만(설계상), 최종 보고 전달률이 98%에서 27%로 바뀌었다.
- **prompt 지시만으로는** 차이가 +6.2%p(95% CI [+1.6, +10.7])로, 판정은 "판단 불가(정밀도 부족)"이다.

> **English summary.** Phase 1, with hypotheses and criteria committed before the eval, over 48 cases from 24 domains and 4 local 7–8B LLMs: 7 of 8 LLM comparisons were supported. Among the comparisons not fixed by design, adding automatic retry on top of idempotency keys raised clean completion by +44.8 pp; receipt lookup after failed retries raised report accuracy by +30.5 pp; verified evidence cut false success claims by 24.3 pp. A completion gate prevented premature reports by design, but final-report delivery went from 98% to 27%. Faults are injected, most domains are not field records, and no claim is made about larger models.

<!-- /summary -->

| 항목 | 내용 |
|---|---|
| 범위 | 1단계(보호 장치 ablation). 이후 단계는 별도 저장소로 낸다 |
| 사례 | 공개 데이터 24개 domain에서 변환한 286건 중 평가 48건(domain당 2건) |
| LLM | qwen3:8b, llama3.1:8b, granite3.3:8b, mistral:7b (ollama, temperature 0) |
| 실행 | LLM당 1,465 trial, 비교 9개(LLM 8개, scripted 1개) |
| 등록 | 가설·판정 기준·표본·seed를 평가 실행 전에 commit하였다(아래 [등록과 기록](#7-등록과-기록)) |
| 역할 | 1인 프로젝트. 설계, 구현, 데이터 조사와 변환, 문서 작성에 AI 코딩·조사 도구를 사용하였다 |

## 1. 질문

상태를 바꾸는 multi-agent 실행에 장애를 주입했을 때, 실행 제어(registry, 멱등 키, 자동 재시도, receipt 조회)와 보고 보증(evidence, completion gate, 보고 검증)의 각 스위치가 실행 결과와 최종 보고를 얼마나 바꾸는가?

## 2. 설계

### 2.1 네 가지를 나누어 본다

| 기호 | 뜻 | 만드는 곳 |
|---|---|---|
| S | 실제 상태(효과 원장) | tool backend만 기록한다. agent와 보고 code는 읽지 못한다 |
| O | agent가 관측한 것 | tool 응답. 장애가 있으면 S와 다를 수 있다 |
| V | 검증한 증거 | tool receipt, 실행 결과물, 읽기 tool의 결과만으로 만든다 |
| R | 최종 보고 | Supervisor agent가 제출한 구조화 필드 |

Supervisor가 Worker들에게 일을 맡기는 구조이다. 정상 경로는 정답 행동을 재생하고, agent는 첫 이상 결과를 본 순간부터 자기 turn이 끝날 때까지 LLM으로 행동한다.

### 2.2 장애

장애는 **주입한 것**이다. 원자료에는 응답 유실 기록이 없으며, 이 연구는 장애의 실제 빈도를 말하지 않는다. 장애는 위치(M1–M10: 위임, 모델 호출, tool 실행 전·중·후, 보고, 결과 전달, 취합 시점, 최종 전달) × 지속성(일시·지속) × 원인으로 정의한다([`faults.py`](src/mea/faults.py)).

### 2.3 비교군(arm)

| arm | 더한 것 |
|---|---|
| B0 | 보호 장치 없음 |
| B1 | B0 + 역할 prompt의 timeout·위임·보고 지시 |
| B2 | B0 + registry(위임 멱등, 수락 조회, 결과 저장·재전달, 모델 호출 재시도) |
| X-KEY | B2 + 멱등 키 |
| X-RETRY | B2 + 자동 재시도(키 없음) |
| X-KR | B2 + 멱등 키 + 자동 재시도 |
| B3 | X-KR + receipt 조회 |
| B4-GATE | B3 + 검증한 증거 |
| B4 | B4-GATE + completion gate |
| B6 | B4 + 보고 검증 |

### 2.4 등록 비교

각 비교는 스위치 하나만 다르다. 차이는 항상 treat − base이다.

| ID | base → treat | 결과 지표 | 가설 방향 |
|---|---|---|---|
| H1 | B0 → B1 | 정상 종결 | 증가 |
| H2 | B0 → B2 | 위임 정확 | 증가 |
| H3 | B2 → X-KEY | 효과 정확히 한 번 | 증가 |
| H4 | X-KEY → X-KR | 정상 종결 | 증가 |
| H5 | X-RETRY → X-KR | 중복 효과 | 감소 |
| H6 | X-KR → B3 | 보고 정확 | 증가 |
| H7 | B3 → B4-GATE | 허위 성공 | 감소 |
| H8 | B4-GATE → B4 | 조기 종료 | 감소 |
| H9 | B4 → B6 | 보고 적절(확인 불가는 UNKNOWN 인정) | 증가 |

H5는 결과가 설계로 정해지는 동작 확인이어서 LLM 없이 scripted model로 본다. 지표의 정의, 장애 배정, 통계(domain과 사례의 2단계 bootstrap, Holm 보정), 판정 규칙은 [등록 계획](docs/PLAN_P1.md)에 있다. 판정 기준은 dev pilot을 본 뒤에 정하였으며, pilot의 사례는 평가에 들어가지 않는다.

## 3. 데이터와 출처 등급

24개 domain의 공개 데이터를 같은 사례 형식으로 바꾸었다. 모두 286건이며, 1단계 평가는 domain마다 2건씩 48건을 쓴다. 출처 등급은 배포자의 설명을 근거로 판단하였다.

| 출처 등급 | domain 수 |
|---|---:|
| 현장 기록 | 6 |
| 사람이 만들었거나 실험 환경에서 기록 | 4 |
| 벤치마크·모의·합성 | 14 |

점검 조건, 중복 방어 유형, 요청 문장은 대부분 변환 과정에서 정하였다. 원본, 라이선스, 변환 내용은 [domain별 표](data/README.md), [데이터 문서](docs/DATA.md), [NOTICE](NOTICE)에 있다. 원자료는 저장소에 넣지 않는다.

## 4. 결과

아래 절은 `scripts/fill_readme.py`가 `results/p1_verdict/p1.json`에서 만든다. 손으로 고치지 않는다.

<!-- results: WP6 -->

1단계 등록 판정이다. 평가 사례 48건, domain 24개, LLM 4종이며 LLM 비교에서 짝 없는 trial은 0건이다. 차이는 treat − base이고, p 값은 Holm 보정 값이다. 95% CI는 보정하지 않았다.

| 가설 | 비교 | 결과 지표 | 차이(%p) | 95% CI(%p) | p(Holm) | 짝 | 전달률(base → treat) | 판정 |
|---|---|---|---|---|---|---|---|---|
| H1 | B0 → B1 | 정상 종결 | +6.2 | [+1.6, +10.7] | 0.0094 | 384 | 99% → 99% | 판단 불가(정밀도 부족) |
| H2 \* | B0 → B2 | 위임 정확(누락·중복 없음) | +65.1 | [+61.8, +68.4] | 0.0016 | 576 | 78% → 100% | 지지 |
| H3 \* | B2 → X-KEY | 효과 정확히 한 번 | +29.0 | [+18.3, +39.6] | 0.0016 | 100 | 99% → 100% | 지지 |
| H4 | X-KEY → X-KR | 정상 종결 | +44.8 | [+37.2, +52.9] | 0.0016 | 384 | 99% → 100% | 지지 |
| H6 | X-KR → B3 | 보고 정확 | +30.5 | [+24.5, +36.7] | 0.0016 | 384 | 99% → 99% | 지지 |
| H7 | B3 → B4-GATE | 허위 성공 | -24.3 | [-29.3, -19.1] | 0.0016 | 288 | 97% → 100% | 지지 |
| H8 \* | B4-GATE → B4 | 조기 종료 | -77.1 | [-83.9, -70.3] | 0.0016 | 192 | 98% → 27% | 지지 |
| H9 \* | B4 → B6 | 보고 적절(확인 불가는 UNKNOWN 인정) | +50.2 | [+46.4, +53.6] | 0.0016 | 576 | 100% → 100% | 지지 |

\* treat의 값이 설계로 거의 정해지는 비교.

### 읽을 때의 주의

- **H1.** 95% CI [+1.6, +10.7]%p는 0보다 크지만 최소 효과 δ=10%p는 확립하지 못하였다. 따라서 "판단 불가(정밀도 부족)"이며, "효과 없음"이 아니다. LLM에 따라 차이의 부호가 갈리나, 이는 기술용 관찰이며 판정에 쓰지 않는다.
- **H2·H3·H8·H9.** treat의 값이 설계로 거의 정해진다. 여기서 "지지"는 보호 장치가 없을 때 LLM이 그만큼 자주 실패한다는 뜻이며, LLM이 좋아졌다는 뜻이 아니다.
- **H4.** 차이에는 자동 재시도가 timeout을 LLM에 숨기는 효과가 섞여 있다. 둘을 나누지 못한다.
- **H5.** LLM 결과가 아니라 scripted model의 동작 확인이다. X-RETRY → X-KR, 중복 효과 -100.0%p(짝 25개), 판정 "확인". p 값은 없고 Holm 보정에 넣지 않는다.
- **H7.** 계획한 LLM 짝 384개 가운데 96개가 분모 밖이라 제외되어 288개로 계산하였다. 분모는 실행 뒤의 실제 상태로 정해지므로, 차이는 분모에 든 trial에 한정된다.
- **H8.** 조기 종료의 차이 -77.1%p는 최종 보고 전달률이 98%에서 27%로 떨어진다는 사실과 함께 읽어야 한다. 최종 보고가 전달되지 않은 trial은 조기 종료로 세지 않는다.

### LLM별 차이(판정에 쓰지 않음)

값은 %p이며 괄호는 짝의 수이다. 기술용이다.

| 가설 | granite3.3:8b | llama3.1:8b | mistral:7b | qwen3:8b |
|---|---|---|---|---|
| H1 | -10.4 (96) | +2.1 (96) | -5.2 (96) | +38.5 (96) |
| H2 | +70.1 (144) | +40.3 (144) | +89.6 (144) | +60.4 (144) |
| H3 | +0.0 (25) | +56.0 (25) | +36.0 (25) | +24.0 (25) |
| H4 | +59.4 (96) | -2.1 (96) | +40.6 (96) | +81.2 (96) |
| H6 | +40.6 (96) | +2.1 (96) | +31.2 (96) | +47.9 (96) |
| H7 | -40.3 (72) | -4.2 (72) | -13.9 (72) | -38.9 (72) |
| H8 | -89.6 (48) | -93.8 (48) | -83.3 (48) | -41.7 (48) |
| H9 | +34.0 (144) | +93.8 (144) | +47.2 (144) | +25.7 (144) |

자세한 값은 [보고서](report/index.html)와 [판정 출력](results/p1_verdict/p1.md)에 있다. 판정 출력의 "제외" 열은 scripted 짝까지 세며, 이 절과 보고서는 LLM 짝만 센다.

<!-- /results -->

## 5. 한계

### 결과가 옮겨지는 범위

- **장애는 주입한 것이다.** 원자료에는 응답 유실 기록이 없으며, 실제 빈도를 말할 수 없다.
- **LLM은 open weight 7–8B 네 종이다**(qwen3:8b, llama3.1:8b, granite3.3:8b, mistral:7b). 더 큰 LLM에 결과가 옮겨진다고 주장하지 않으며, 소형 LLM이 낫다고도 주장하지 않는다. 네 종은 LLM 모집단의 표본이 아니다. LLM당 trial은 1회이고 반복 seed는 없다.
- **대부분의 domain은 현장 기록이 아니다.** 24개 가운데 현장 기록은 6개, 사람이 만들었거나 실험 환경에서 기록한 것은 4개, 벤치마크·모의·합성이 14개이다.
- **변환한 사례, 점검 조건, 중복 방어 유형은 사람이 검수하지 않았다.**
- **H3과 H5는 다시 적용되는 tool을 쓰는 사례만 잰다.** 거절형이나 변화 없음형으로 일반화하지 않는다.
- **domain당 2건**이어서 domain별 값은 정밀하지 않다.

### 비교를 읽는 방법

- **설계가 treat를 거의 정하는 비교가 있다**(H2, H3, H8, H9). H2는 registry가 일시 장애를 LLM에 보이기 전에 재시도하고, H3은 멱등 키가 중복 적용을 막으며, H8은 gate가 이른 보고를 거절한다. H9의 B6은 위반한 필드를 검증된 값으로 바꾸므로, 검증이 없을 때 LLM이 틀리는 정도를 재는 것에 가깝다. Supervisor가 보고를 제출하지 못하면 B6은 작동하지 않는다.
- **B6의 재생성 안내에는 기대 값이 들어 있다.** LLM이 스스로 고친 것과 받아쓴 것을 나눌 수 없다.
- **자동 재시도 비교(H4)에는 timeout을 LLM에 숨기는 효과가 섞여 있다.**
- **completion gate는 보고를 끝내 전달하지 못하게 만들 수 있다.** 조기 종료 비교는 arm별 전달률과 함께 읽는다.
- **H7의 분모는 실행 뒤의 실제 상태로 정해진다.** 실제로 목표를 달성하고 점검이 끝난 trial은 빠진다. 한 arm만 분모 밖이어도 짝이 빠지므로, 두 arm의 행동에 따른 선택이 생길 수 있다.

### 판정 기준과 선행 연구

- **판정 기준은 dev pilot을 본 뒤에 정하였다.** pilot과 평가는 사례가 겹치지 않으며 결과를 합치지 않는다. 최소 효과(δ)와 판정 규칙은 pilot을 읽지 않고 쓴 초안에서 바꾸지 않았다.
- **선행 연구와는 직접 비교할 수 없다.** 지표의 정의, 특히 보고를 채점하는 방식이 다르다. 이름이 같은 "정상 종결"도 같은 값이 아니다.

## 6. 재현 방법

Python 3.12와 [uv](https://docs.astral.sh/uv/)가 필요하다. 실험 code와 보고서 생성기는 표준 라이브러리만 쓴다. `data/cases/`가 저장소에 있으므로 원자료 없이 실행할 수 있다.

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q
```

LLM 없이 전체 연결을 확인한다. scripted model의 출력은 연구 결과가 아니다.

```bash
.venv/bin/python scripts/run_p1.py --model scripted --split dev --cases 24 --out /tmp/mea-check
PYTHONPATH=src .venv/bin/python -m mea.eval_p1 /tmp/mea-check/scripted.jsonl --out /tmp/mea-check/eval
.venv/bin/python scripts/make_report.py /tmp/mea-check/eval --out /tmp/mea-check/index.html
```

평가를 다시 실행하려면 [ollama](https://ollama.com)(등록 실행은 0.31.1)에 네 모델을 받아 둔다. weight digest는 실행마다 `<model>.meta.json`에 기록된다. runner는 끊긴 곳부터 이어 쓰므로 **새 폴더**를 지정한다. 모델은 하나씩 실행한다. 동시 요청은 temperature 0에서도 출력을 바꾸었다([검토 기록](docs/REVIEW.md)).

```bash
for m in qwen3:8b llama3.1:8b granite3.3:8b mistral:7b; do
  .venv/bin/python scripts/run_p1.py --model "$m" --split eval --cases 48 --out rerun/llm
done
.venv/bin/python scripts/run_p1.py --model scripted --split eval --cases 48 --out rerun/scripted
PYTHONPATH=src .venv/bin/python -m mea.eval_p1 \
  rerun/llm/{qwen3:8b,llama3.1:8b,granite3.3:8b,mistral:7b}.jsonl rerun/scripted/scripted.jsonl \
  --plan-cases 48 --out rerun/verdict
.venv/bin/python scripts/make_report.py rerun/verdict
```

등록 계획이 추정한 LLM 실행 시간은 약 7시간이다. 다른 장비와 ollama 버전에서는 출력이 달라질 수 있다.

## 7. 등록과 기록

- 가설, 판정 기준, 평가 사례, seed, 판정 code는 평가 실행 전에 비공개 개발 이력의 commit 하나로 고정하였다([등록 계획](docs/PLAN_P1.md)). 실행 기록(`results/pilot/p1_eval/*.meta.json`)의 `commit`에는 당시 hash `d05a3c9223ce464a965e515b6b4cfe35dac7d496`가 남아 있다.
- 판정을 마친 뒤 commit 메시지만 정리하여 그 hash는 `aed31efe99ac1e2bb5a309e21b21dc0aa1d25ab6`로 바뀌었다. 파일 내용을 나타내는 tree hash `394254c1deff66964ef22a4573a43e3dc734ebe1`는 같다.
- 이 공개 저장소는 그 뒤에 새 이력으로 만들었으므로 두 commit을 여기서 직접 확인할 수는 없다. 외부 기관에 등록한 것도 아니다.
- raw LLM 출력(`results/pilot/`)은 실행한 그대로이며, 판정 출력(`results/p1_verdict/`)은 등록한 code로 한 번 만든 것이다. 그 뒤의 분석은 모두 사후 분석으로 표시하였다([검토 기록](docs/REVIEW.md)).

## 8. 저장소 구성

| 경로 | 내용 |
|---|---|
| `src/mea/` | 실험 code. 효과 원장(`oracle.py`), tool gateway·coordinator·evidence·reporting(`runtime/`), 사례 해석기(`domains/state_world.py`), 장애(`faults.py`), arm(`baselines.py`), 등록 비교(`design.py`), 채점(`metrics.py`), 통계(`stats.py`), 판정(`eval_p1.py`) |
| `data/cases/` | 24개 domain의 사례 파일. 출처와 의무는 [data/README.md](data/README.md) |
| `scripts/` | 사례 변환(`build_cases_*.py`), 실행(`run_p1.py`), 보고서(`make_report.py`), README 결과 절(`fill_readme.py`) |
| `results/pilot/` | raw LLM 출력. `p1_dev*`는 기준을 정한 dev pilot이며 평가와 합치지 않는다. `p1_eval`이 등록 평가이다 |
| `results/scripted/`, `results/p1_verdict/` | scripted 실행과 등록 판정 출력 |
| `report/index.html` | 판정 출력에서 만든 보고서. 내려받아 브라우저로 연다 |
| `docs/` | 공통 설계(`PLAN.md`), 1단계 등록(`PLAN_P1.md`), 검토 기록(`REVIEW.md`), 데이터 조사(`DATA.md`) |
| `tests/` | 단위·통합 test. 효과 원장을 agent와 보고 code가 import하지 못하게 하는 test를 포함한다 |

## 9. 라이선스

- **code, test, 문서, 자체 출력.** [Apache License 2.0](LICENSE). Copyright 2026–2027 genelyuu. 재배포할 때는 [NOTICE](NOTICE)를 함께 넘긴다.
- **데이터.** `data/cases/`는 제3자 데이터를 변환한 것이며 원본의 조건을 따른다. 출처별 조건은 [domain별 표](data/README.md)와 [NOTICE](NOTICE)에, MIT 출처의 라이선스 전문은 [LICENSES/](LICENSES/README.md)에 있다.
  - `travel_expense`와 `service_desk`는 **비상업 조건**(CC BY-NC 4.0)이다.
  - `spreadsheet`는 **동일조건변경허락**(CC BY-SA 4.0)이다.
- **실행 기록과 보고서.** `results/`와 `report/`에는 사례의 요청 문장, 식별자, 값이 들어 있다. 그 부분은 해당 domain의 조건을 따르고, 나머지는 Apache License 2.0이다.
