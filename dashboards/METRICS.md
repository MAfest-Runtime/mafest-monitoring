# 지표 대응표

`metrics-catalog.json`이 기계 판독 정본이고, `scripts/check_dashboards.py`가 대시보드 PromQL의 모든 지표 이름이 여기 있는지 검사한다.
**지원**은 코드/원본으로 이름과 라벨을 확인한 것, **배포 후 확인**은 소스·원본에는 있으나 실제 `/metrics` 표본을 아직 보지 못한 것이다.

## vLLM (v0.29.0 소스 기준, 배포 후 확인)
| 지표 | 쓰는 패널 | 비고 |
|---|---|---|
| `vllm:num_requests_running` / `num_requests_waiting` | 스케줄러 상태, 요약 | 엔진 대기열. mafest API 대기열과 다름 |
| `vllm:num_requests_waiting_by_reason` | 대기 사유별 | 사유 라벨 이름(`reason`)은 소스 문구 기준 |
| `vllm:kv_cache_usage_perc` | KV 사용률 | 0~1 (원본의 `gpu_cache_usage_perc` 대체) |
| `vllm:num_preemptions_total` | 선점 | |
| `vllm:prompt_tokens_total` / `generation_tokens_total` | 토큰 처리량 | |
| `vllm:prefix_cache_queries_total` / `prefix_cache_hits_total` | prefix cache 적중률 | 분모 0은 값 없음 |
| `vllm:time_to_first_token_seconds_*` | TTFT | 브라우저 첫 표·첫 문장 시간 아님 |
| `vllm:request_time_per_output_token_seconds_*` | TPOT | 원본의 `time_per_output_token_seconds` 대체 |
| `vllm:inter_token_latency_seconds_*` | ITL | |
| `vllm:e2e_request_latency_seconds_*` | E2E | 엔진 기준 |
| `vllm:request_queue_time_seconds_*` / `request_prefill_time_seconds_*` | 큐·prefill 시간 | |
| `vllm:request_success_total{finished_reason}` | 종료 사유별 | 정상 답변 성공이 아님 |
| `vllm:request_prompt_tokens_bucket` / `request_generation_tokens_bucket` | 길이 분포 | |

**미지원(제거)**: `gpu_cache_usage_perc`, `cpu_cache_usage_perc`, `num_requests_swapped`, `time_per_output_token_seconds`.

## DCGM (배포 후 확인)
`DCGM_FI_DEV_GPU_UTIL`(0~100 %), `FB_USED`·`FB_FREE`(MiB), `GPU_TEMP`, `POWER_USAGE`, `SM_CLOCK`(MHz).
**미지원**: `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE`(profiling), `DCGM_FI_DEV_XID_ERRORS`(현재 확인된 목록에 없음 — 정상 0으로 그리지 않음).
GPU 식별 라벨(`gpu`, `UUID`, `modelName`, `Hostname`)은 실제 표본으로 확인한다. exporter 설정은 바꾸지 않는다.

## CloudNativePG (배포 후 확인)
수집 상태(`cnpg_collector_up`), Primary/Replica 역할(`cnpg_pg_replication_in_recovery`), 연결·대기(`cnpg_backends_*`), 트랜잭션·튜플·교착,
WAL 수(`cnpg_collector_pg_wal`), 복제 지연(`cnpg_pg_replication_lag`, `cnpg_pg_stat_replication_*_lag_seconds`), 크기·xid age, Pod·스토리지(kube-state/kubelet).
**제외**: 백업·WAL 아카이브·Operator·Extensions·Alertmanager 패널(현재 수집/구성 확인 전). 추가 SQL 수집·별도 exporter가 필요한 패널은 지원하지 않는다.
`cnpg_pg_replication_lag`는 마지막 트랜잭션 재생 이후 경과 시간이라 유휴 DB에서는 실제 복제 지연이 아닐 수 있다.

## mafest 앱 (코드 확인, origin/main 28a4725)
| 지표 | 라벨(닫힌 집합) | 대시보드 사용 | 한계 |
|---|---|---|---|
| `mafest_http_requests_total` | endpoint, status_class | 검색 요청률·상태 | 스트림 status는 시작 시점 200 고정 |
| `mafest_http_request_duration_seconds` | endpoint | 검색 p50/p95 | **search_stream은 스트림 종료까지**. 첫 표·첫 문장 시간 아님. 최대 버킷 90초 |
| `mafest_answer_outcome_total` | outcome, generated_by | /answer 경로 결과 | **`/v1/search` outcome·generated_by 지표는 없음(미지원)** |
| `mafest_answer_stage_failures_total` | stage | 단계 실패 | 스트림 시한 초과는 여기서만 |
| `mafest_search_queue_length` / `_wait_seconds` / `_timeouts_total` | – | API 검색 대기열 | vLLM 대기열 아님. timeouts는 대기 취소+비스트림 실행 중 시한 초과 포함 |
| `mafest_llm_calls_total` | feature, result | LLM 호출 결과 | |
| `mafest_llm_fallbacks_total` | feature | fallback | summary·suggest만 |
| `mafest_llm_rejected_items_total` | feature | 검증 제외 | 요청 실패율·오답률 아님 |
| `mafest_db_pool_borrow_wait_seconds` / `_timeouts_total` / `_discards_total` | pool, reason | DB 풀 | |
| `mafest_db_retries_total` | result | 재시도 | |
| `mafest_domain_runner_failures_total` | kind | 상품군 러너 실패 | 상품군 이름 라벨 없음 |
| `mafest_dependency_up` | target | 저장소 가용 | **요청 처리로 갱신되는 마지막 관측값**(능동 health check 아님) |
| `mafest_readiness_checks_total` | result | readiness | |

**앱에 없는 것**: `process_*`·`python_gc_*`(전용 레지스트리), `/v1/search`의 outcome·generated_by, vLLM 대기를 재는 앱 지표, 해석 보조·admission 지표.
API CPU·메모리는 cAdvisor(`container_*`), Ready·재시작은 kube-state-metrics를 쓴다. 공개 경로의 429(Traefik rate-limit)는 앱 지표에 보이지 않는다.
