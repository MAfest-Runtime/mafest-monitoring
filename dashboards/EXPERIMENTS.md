# 실험별 관측 대응표

대시보드 준비와 실험 실행은 구분한다. 이 문서는 "무엇을 어느 패널에서 보고, 무엇은 별도 기록이 필요한가"만 정한다.
실험 기록 양식은 persona-ops-lab의 `experiments/_template/RECORD.md`다(실험 절차는 ops-lab이 계속 소유한다).

| 대상 | 대시보드에서 확인 | 별도 실험 기록이 필요한 내용 |
|---|---|---|
| 4번 용량·포화·과부하 제어 | vLLM: 실행·대기 요청, 토큰 처리량, TTFT·TPOT·E2E p95, 큐 시간, KV, preemption / GPU: VRAM·사용률·전력 / 재시작(Pod) | 투입 부하, 지연 기준을 만족한 처리량, 제어 ON/OFF 조건, 거절·취소·회복 시간 |
| E1 기능별 지연 | mafest: 검색 HTTP p50/p95, LLM 호출 결과 / vLLM: TTFT·E2E | 해석·조회·요약·제안별 시간, 첫 표·첫 문장·완료 시각 |
| E2 prefix caching | vLLM: prefix cache 적중률, TTFT, 처리량 | OFF/ON, cold/warm, 실제 입력의 공통 prefix 조건 |
| E3 동시 사용자 | vLLM: 대기열·p95·KV / GPU 변화 / mafest: 검색 대기열·실패 | 실제 동시성(1·2·4·8), 요청 수, 성공·실패·취소 분모 |
| E4 SSE 중 API 강제 종료 | mafest: API Ready·재시작, 검색 실패, LLM 취소(`cancelled`) / vLLM: 대기열 | 종료·끊김 감지·1회 재요청·완료 시각, 결과 일치, 대상 생성 요청 정리 |
| E5 GPU 꺼짐(관측 준비만) | vLLM 수집 상태(`up`), LLM 연결 실패(`connection`/`timeout`), fallback, 검색 outcome(HTTP 상태) | 조회 결과 유지, 화면 동작, 복구 후 생성 재개. **GPU 종료 실행은 별도 승인 대상** |
| E6 DB Primary 중단 | CNPG: 역할·복제·연결 / mafest: API Ready, 연결 폐기·재시도·풀 대기 | 실제 Replica 승격, rw 대상 변경, 첫 정상 검색, 실패 요청 |
| E7 튜닝 | vLLM: TTFT·TPOT·E2E·처리량·KV / GPU: 전력·사용률 | 변경 설정, 동일 입력의 품질 회귀, 실행 시간·비용 |

## 해석하지 않는 것
- vLLM TTFT ≠ 브라우저 첫 표·첫 문장 시간. SSE의 HTTP 시간은 스트림 종료까지다.
- 엔진 종료 요청 수(`request_success_total`) ≠ mafest 품질을 만족한 처리량.
- GPU 메모리 감소 ≠ 실제 청구 비용 감소.
- HTTP 200 ≠ 정상 검색·정상 생성(스트림은 시작 시점에 200).
- **API 검색 대기열(`mafest_search_queue_*`) ≠ vLLM 엔진 대기열(`vllm:num_requests_waiting`)**. 서로 다른 것이다.
- E4의 강제 종료 실험 ≠ 기존 정상 종료·drain 검사.
- E6에서 **같은 Primary가 재시작한 것은 Replica 승격 성공이 아니다.** 역할(`cnpg_pg_replication_in_recovery`)과 rw 대상 변경을 함께 확인한다.
- 공개 경로 rate-limit의 429를 GPU 포화로 해석하지 않는다(앱·vLLM 지표에 나타나지 않음).
- `mafest_llm_rejected_items_total`은 요청 실패율·틀린 답변 비율이 아니다.
- 현재 없는 지표(해석 보조·admission·`/v1/search` outcome)는 구현된 것처럼 읽지 않는다.

## 시간 해상도
Prometheus 수집 간격은 30초다. 그보다 짧은 E4·E6 사건은 클라이언트 시각, 프로세스 기록, DB 상태 확인(psql/CNPG 상태)을 함께 남긴다.
실험 시작·종료·장애 주입·설정 변경에는 Grafana annotation을 태그 `experiment`로 남기면 모든 대시보드에 표시된다.
