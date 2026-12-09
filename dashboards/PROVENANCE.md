# 대시보드 출처와 수정 내역

원본은 **검토한 revision의 주소와 sha256으로 고정**했다. 처음 검토한 다운로드 시각은 모두 2026-10-10(UTC)이다.
원본 파일은 Git에 넣지 않는다. grafana.com 게시 조건(라이선스)을 확인하지 않은 채 공개 레포로 재배포하지 않기 위해서다.
`scripts/build_dashboards.py`가 처음 실행될 때 받아 `dashboards/upstream/`(Git 제외)에 두고, sha256이 다르면 멈춘다.
2026-12-09에 세 원본을 다시 받아 기록한 sha256과 바이트 단위로 같음을 확인했다.

## vLLM — Grafana 23991 revision 3
- URL: https://grafana.com/api/dashboards/23991/revisions/3/download (최신 revision, 2025-09-02 갱신)
- 원본(Git 제외): `vllm-23991-r3.json`, 40,890 B, sha256 `3f617bcc09d5f0eaf1fb12e333f13c6a75d1ae37440116016db4d8b64376d870`
- 라이선스: grafana.com API 메타에 라이선스 필드가 없다(명시 없음). 구조 참고 대상인 vLLM 프로젝트(공식 대시보드 포함)는 Apache-2.0.
  원본 패널 구성을 유지하고 쿼리·라벨을 현재 환경에 맞게 고쳤으며, 재배포 전 grafana.com 게시 조건 확인이 필요하다(미확인).
- **공식 대시보드와 비교한 선택 이유**: vLLM 저장소의 `examples/observability/dashboards/grafana/{performance,query}_statistics.json`
  (commit 기준 v0.29.0/main 동일, 패널 20·18)은 datasource/job 고정이 없지만 실행·대기 요청, KV 사용률, prefix cache 패널이 없다.
  실험(대기열·KV·prefix cache)에 필요한 패널이 23991에 있고 수정 범위(쿼리·라벨·소수 패널 추가)가 크지 않아 23991을 기반으로 했다.
- 수정(`build_vllm`):
  - datasource 고정 uid `Prometheus` → `prometheus`; `job="vllm-service"` 제거, 변수 `job`·`model_name`(실제 라벨에서 조회)
  - `gpu_cache_usage_perc` → `kv_cache_usage_perc`; `cpu_cache_usage_perc`·`num_requests_swapped` 제거(미지원 안내)
  - `time_per_output_token_seconds` → `request_time_per_output_token_seconds`
  - `request_success_total`은 종료 사유(`finished_reason`)별로 표시하고 "정상 답변 성공"이라 부르지 않음
  - 분위수는 `sum by (le, …)`로 합산; 추가 패널: 수집 상태, 실행·대기 요약, 대기 사유별, preemption, queue/prefill/ITL 시간, prefix cache 적중률
  - 제목·설명 한국어, 고정 UID `persona-vllm`, 기본 30분·새로고침 30초
- 지표 이름은 vLLM v0.29.0 `vllm/v1/metrics/loggers.py`로 확인(실제 `/metrics` 표본은 배포 후 확인).

## NVIDIA DCGM — Grafana 12239 revision 2
- URL: https://grafana.com/api/dashboards/12239/revisions/2/download (최신 revision, 2021-09-23 갱신). NVIDIA도 이 ID를 공식 대시보드로 안내한다.
- 원본(Git 제외): `dcgm-12239-r2.json`, 17,835 B, sha256 `7964f18e887229776641132095f41df561b8e29323e6be3d4d2f7c681f2e4dfe`
- 라이선스: grafana.com 메타에 필드 없음. NVIDIA dcgm-exporter 저장소(같은 대시보드의 사본 `grafana/dcgm-exporter-dashboard.json`)는 Apache-2.0.
- 수정(`build_dcgm`): `__inputs`/`${DS_PROMETHEUS}` 제거, 구형 `graph`(schema 22) 패널을 `timeseries`로 변환(배치·쿼리 유지),
  VRAM 단위를 MiB(`mbytes`)로 맞추고 FB_FREE·사용 비율 추가, Tensor Core(profiling) 패널 제거, XID는 정상 0으로 그리지 않고 미지원 안내,
  변수는 실제 라벨(`label_values`)로 구성.

## CloudNativePG — Grafana 20417 revision 4
- URL: https://grafana.com/api/dashboards/20417/revisions/4/download (최신 revision, 2025-04-14 갱신)
- 원본(Git 제외): `cnpg-20417-r4.json`, 252,772 B, sha256 `f9820909e9eea45d537ef22f2703953082d267ac1d0f530f212d44d729600faa`
- 공식 저장소 대조: cloudnative-pg/grafana-dashboards `charts/cluster/grafana-dashboard.json` (commit `47e4c51219fdbb3c7ef2c4d91a2d8855e9ca1880`,
  253,385 B, sha256 `89290731e516104f57673746fff65916ba2e749c4b942144a03eb53ff9dae7a8`). 같은 uid(`cloudnative-pg`)·최상위 패널 66개이나
  dashboard version(2 vs 4)과 바이트가 달라 **동일 파일이 아니다** — 지시대로 20417 r4를 고정 사본으로 쓴다.
- 라이선스: 공식 저장소 LICENSE는 Apache-2.0. grafana.com 메타에는 필드 없음.
- 수정(`build_cnpg`): `__inputs`/`${DS_*}` 제거(`DS_EXPRESSION`은 `__expr__`로), datasource 선택 변수 제거, `operatorNamespace` 변수 제거,
  기본 `namespace=mafest-data`·`cluster=mafest-db`, 기본 30분(원본 7일), 고정 UID `persona-cnpg`.
  백업·WAL 아카이브·Operator·Extensions 영역, Alertmanager 의존 `alertlist`, 그 지표를 쓰는 Health 요약 패널은 현재 수집/구성되지 않아 제거하고 제외 영역을 텍스트로 안내.
  복제 지연 계열 패널 설명에 "유휴 DB에서는 마지막 재생 이후 경과 시간이 실제 지연이 아닐 수 있다"는 제한을 추가.

## mafest 서비스·복구 — 자체 제작
- 앱 지표 이름·닫힌 라벨은 mafest `src/mafest/common/metrics.py`(origin/main 28a4725)를 따른다. 범용 FastAPI 대시보드를 위해 앱 지표를 바꾸지 않는다.
- 질문·상품 ID·request_id·DSN·SQL을 라벨/쿼리에 쓰지 않는다.
