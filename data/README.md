# 사례 데이터

`data/cases/`는 24개 domain의 공개 데이터를 공통 사례 형식으로 바꾼 것이며 모두 286건이다. 아래 표는 [provenance.json](provenance.json), [NOTICE](../NOTICE), [데이터 문서](../docs/DATA.md) 0절, 사례 파일, 원자료의 manifest에 있는 값만 옮긴 것이다. 그 자료에 저작자나 URL이 없으면 "미확인"으로 적었다. 출처 등급은 배포자의 설명을 근거로 판단하였다.

"중복 방어"는 사례의 대상 작업(`target_tool`)을 다시 호출했을 때의 동작이며, 재적용 / 거절 / 변화 없음의 사례 수로 적는다.

| domain | 원본 데이터 | 저작자·배포자 | 라이선스 | 원본 URL | 출처 등급 | 사례 | 중복 방어 (재적용/거절/변화 없음) | 이용 의무 |
|---|---|---|---|---|---|---:|---|---|
| `cloud_vm` | Azure Trace for Packing 2020 | 미확인 | CC-BY-4.0 | <https://github.com/Azure/AzurePublicDataset/blob/master/AzureTracesForPacking2020.md> | 현장 기록 | 12 | 6 / 6 / 0 | 저작자 표시, 변경 표시 |
| `e_invoicing` | Electronic Invoicing Event Logs | 미확인 | CC0 1.0 | <https://data.4tu.nl/datasets/2e238d09-0b59-4800-a8ab-b49ec20c5a20> | 현장 기록 | 12 | 0 / 9 / 3 | 표시 의무 없음(출처는 적는다) |
| `hospital` | Urineweginfectie (UWI-casus) logboek | 미확인 | CC BY 4.0 | <https://data.4tu.nl/articles/_/12826727> | 현장 기록 | 12 | 0 / 9 / 3 | 저작자 표시, 변경 표시 |
| `insurance_claims` | Claims Management Log Dataset with Digital Documents | 미확인 | CC BY 4.0 | <https://data.mendeley.com/datasets/kdcspz6xtn/1> | 현장 기록 | 12 | 6 / 6 / 0 | 저작자 표시, 변경 표시 |
| `public_subsidy` | BPI Challenge 2018: EU CAP direct-payment applications | B.F. van Dongen; Florian Borchert | CC0 1.0 | <https://data.4tu.nl/datasets/443451fd-d38a-4464-88b4-0fc641552632> | 현장 기록 | 12 | 6 / 5 / 1 | 표시 의무 없음(출처는 적는다) |
| `travel_expense` | BPI Challenge 2020: Travel Permit Data | 미확인 | CC BY-NC 4.0 | <https://data.4tu.nl/datasets/db35afac-2133-40f3-a565-2dc77a9329a3/1> | 현장 기록 | 12 | 6 / 6 / 0 | 저작자 표시, 변경 표시, **NC: 비상업 이용만** |
| `booking` | MultiWOZ 2.2 | Paweł Budzianowski | MIT | <https://github.com/budzianowski/multiwoz/tree/master/data/MultiWOZ_2.2> | 사람·실험 환경 | 12 | 12 / 0 / 0 | 저작권·허가 고지 유지 |
| `linux_admin` | NL2Bash | NL2Bash dataset(LICENSE의 저작권 표기) | MIT | <https://github.com/TellinaTool/nl2bash/blob/master/data/README.md> | 사람·실험 환경 | 12 | 5 / 5 / 2 | 저작권·허가 고지 유지 |
| `smart_factory` | An IoT-Enriched Event Log for Smart Factories with Injected Data Quality Issues | Grüger, J.; Schultheis, A.; Malburg, L.; Bertrand, Y. | CC BY 4.0 | <https://zenodo.org/records/15487019> | 사람·실험 환경 | 12 | 6 / 6 / 0 | 저작자 표시, 변경 표시 |
| `spreadsheet` | SpreadsheetBench (912 real spreadsheet questions) | Ma, Z.; Zhang, B.; Zhang, J.; Yu, J.; Zhang, X.; Zhang, X.; Luo, S.; Wang, X.; Tang, J. | CC BY-SA 4.0 | <https://github.com/RUCKBReasoning/SpreadsheetBench> | 사람·실험 환경 | 12 | 6 / 0 / 6 | 저작자 표시, 변경 표시, **SA: 동일조건 배포(변환한 사례 파일에도 적용)** |
| `airline` | tau2-bench airline | Sierra Research | MIT | <https://github.com/sierra-research/tau2-bench> | 벤치마크·모의·합성 | 12 | 7 / 0 / 5 | 저작권·허가 고지 유지 |
| `banking` | algoan-fake-open-banking-en | 미확인 | MIT | <https://github.com/algoan/fake-open-banking-data> | 벤치마크·모의·합성 | 12 | 12 / 0 / 0 | 저작권·허가 고지 유지 |
| `ci_pipeline` | CI pipeline runs with builds, jobs and flaky tests | 미확인 | CC0 1.0 | <https://databasesample.com/datasets/ci-pipeline-runs-with-builds-jobs-and-flaky-tests> | 벤치마크·모의·합성 | 12 | 12 / 0 / 0 | 표시 의무 없음(출처는 적는다) |
| `container_logistics` | Container Logistics Object-centric Event Log | 미확인 | CC BY 4.0 | <https://zenodo.org/records/24330967> | 벤치마크·모의·합성 | 12 | 4 / 6 / 2 | 저작자 표시, 변경 표시 |
| `db_migration` | Schema migration history and drift records | 미확인 | CC0 1.0 | <https://databasesample.com/datasets/schema-migration-history-and-drift-records> | 벤치마크·모의·합성 | 12 | 5 / 7 / 0 | 표시 의무 없음(출처는 적는다) |
| `food_ordering` | food-delivery-evals | TraceVerse Community | Apache-2.0 | <https://huggingface.co/datasets/traceverse-community/food-delivery-evals> | 벤치마크·모의·합성 | 10 | 10 / 0 / 0 | 라이선스 사본·고지 동봉, 변경 표시 |
| `hiring` | (Un)Fair Process Mining Event Logs — hiring subset | 미확인 | CC BY 4.0 | <https://zenodo.org/records/8059489> | 벤치마크·모의·합성 | 12 | 10 / 2 / 0 | 저작자 표시, 변경 표시 |
| `manufacturing` | SuXXES event logs: synthetic production and ERP P2P, M2S, O2C | Wolf, N.; Wittges, H.; Rinderle-Ma, S. | CC BY 4.0 | <https://zenodo.org/records/17756035> | 벤치마크·모의·합성 | 12 | 10 / 2 / 0 | 저작자 표시, 변경 표시 |
| `network_config` | netcfg-config-json | 미확인 | Apache-2.0 | <https://huggingface.co/datasets/huseyinturkdogan/netcfg-config-json> | 벤치마크·모의·합성 | 12 | 6 / 4 / 2 | 라이선스 사본·고지 동봉, 변경 표시 |
| `order_to_cash` | SuXXES event logs: synthetic production and ERP P2P, M2S, O2C | Wolf, N.; Wittges, H.; Rinderle-Ma, S. | CC BY 4.0 | <https://zenodo.org/records/17756035> | 벤치마크·모의·합성 | 12 | 9 / 0 / 3 | 저작자 표시, 변경 표시 |
| `procurement` | SuXXES event logs: synthetic production and ERP P2P, M2S, O2C | Wolf, N.; Wittges, H.; Rinderle-Ma, S. | CC BY 4.0 | <https://zenodo.org/records/17756035> | 벤치마크·모의·합성 | 12 | 10 / 2 / 0 | 저작자 표시, 변경 표시 |
| `retail` | tau2-retail | Sierra Research | MIT | <https://github.com/sierra-research/tau2-bench> | 벤치마크·모의·합성 | 12 | 0 / 9 / 3 | 저작권·허가 고지 유지 |
| `service_desk` | Help Desk Tickets (Synthetic) free sample | 미확인 | CC-BY-NC-4.0 | <https://huggingface.co/datasets/siddhantdotexe123/help-desk-tickets> | 벤치마크·모의·합성 | 12 | 6 / 4 / 2 | 저작자 표시, 변경 표시, **NC: 비상업 이용만** |
| `workplace` | WorkBench | MindsDB | MIT | <https://github.com/olly-styles/WorkBench> | 벤치마크·모의·합성 | 12 | 6 / 3 / 3 | 저작권·허가 고지 유지 |

## 변환 과정에서 정한 것 (`source.derived`)

사례마다 `source.derived`에 원본에 없던 것과 바꾼 것을 적었다. 주요 항목은 다음과 같으며, domain마다 다르다.

- tool 이름, 인자 이름, 상태 field 이름, 선행 조건(guard)과 효과
- 중복 방어 유형. 대부분의 domain에서 작업의 성격을 보고 변환 과정에서 정하였다. `workplace`는 원본 tool의 동작을 따랐고, `retail`은 manifest에 없는 local 사본의 code를 따랐다.
- 점검 조건(`checks`)과, 어떤 작업도 충족하지 못하는 점검 조건(`unmet_check`)
- 요청 문장, 하위 작업의 지시, 새로 만드는 기록의 제목과 본문
- 초기 상태. 앞선 event를 다시 적용하거나 정답 행동이 건드리는 부분만 남겨 구성하였다. 원본에 시작 상태가 없는 domain(`linux_admin` 등)도 있다.
- 이름, email, 주소, 식별자의 치환 또는 삭제, 날짜와 금액의 절삭·반올림

점검 조건, 중복 방어 유형, 변환한 사례는 사람이 검수하지 않았다.

## 장애는 주입한 것이다

원자료 가운데 응답 유실(효과는 적용되었으나 응답이 오지 않은 일)을 기록한 것은 없다. 업무, 식별자, 값, 작업의 이름은 원본에서 왔고 장애는 실행할 때 주입한다. 이 데이터로는 장애의 실제 빈도를 말할 수 없다.

## 원자료

원자료는 저장소에 넣지 않는다. 사례 파일이 저장소에 있으므로 실험과 test는 원자료 없이 실행할 수 있다. 사례를 다시 만들 때만 필요하다.

- 위치: `data/raw`(git에서 제외한 link 또는 폴더). 다른 곳에 두었으면 환경 변수 `P57_DATA_RAW`로 그 폴더를 지정한다. 그 아래에 `archive/<묶음>/`이 있어야 한다(`scripts/_paths.py`).
- 목록: `data/raw/archive/<묶음>/manifest.jsonl`. 항목마다 출처 URL과 라이선스를, `local_files`에 파일별 크기와 SHA-256을 적었다. manifest는 원자료와 함께 있으며 저장소에는 없다. `airline`이 쓴 파일은 manifest에 없다. [p1_manifest.json](p1_manifest.json)은 지금은 쓰지 않는 다른 데이터의 목록이다.
- 내려받는 script는 없다.
- 다시 만든 결과는 임시 폴더에 쓰고 `data/cases/`와 비교한다. `--out`을 생략하면 `data/cases/`를 덮어쓴다.

```bash
export P57_DATA_RAW=/path/to/raw      # data/raw link가 있으면 생략
for n in ops business insurance work public service; do
  .venv/bin/python -I scripts/build_cases_$n.py --out /tmp/cases-check
done
for f in data/cases/*.jsonl; do cmp "$f" "/tmp/cases-check/$(basename "$f")"; done
```

## 비상업·동일조건 데이터

`travel_expense`와 `service_desk`는 비상업 조건(CC BY-NC 4.0)이고, `spreadsheet`는 동일조건변경허락(CC BY-SA 4.0)이다. 2026-12-31 오너 결정으로 세 domain을 모두 포함한다. 조건은 변환한 사례 파일에도 적용된다. `travel_expense`와 `service_desk`의 사례는 상업적으로 이용할 수 없고, `spreadsheet`의 사례를 고쳐 배포할 때에는 같은 조건이나 호환되는 조건을 써야 한다.

## 남은 확인

- 저작자가 "미확인"인 domain 가운데 CC BY 계열은 원본 page에서 저작자를 확인해야 저작자 표시 의무를 다할 수 있다.
- MIT 출처의 라이선스 전문(저작권 표시 포함)은 [LICENSES/](../LICENSES/README.md)에, Apache-2.0 전문은 [LICENSE](../LICENSE)에 있다. 이 저장소 자체의 code와 문서는 Apache-2.0이지만 `data/cases/`는 그것으로 다시 허락하지 않는다.
- 라이선스 조사는 AI 도구가 하였으며 전 항목을 다시 대조하지 않았다. `airline`은 원본 revision이 기록되지 않았다.
