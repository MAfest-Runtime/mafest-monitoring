# 대시보드

GPU 서빙 용량·포화·과부하 제어와 mafest 실험의 지연·캐시·동시성·장애 복구를 보는 Grafana 대시보드 정본이다.

| 파일 | UID | 역할 | 원본 | 배포 |
|---|---|---|---|---|
| `vllm-serving.json` | `persona-vllm` | TTFT·처리량·대기열·KV·prefix cache | Grafana 23991 r3 | 운영(Argo) |
| `gpu-dcgm.json` | `persona-gpu` | GPU 사용률·VRAM·온도·전력·클럭 | Grafana 12239 r2 | 운영(Argo) |
| `postgres-cnpg.json` | `persona-cnpg` | DB 상태·연결·트랜잭션·복제 | Grafana 20417 r4 | 운영(Argo) |
| `mafest-service.json` | `persona-mafest` | 검색 상태·LLM 결과·DB 복구·Pod 상태 | 자체 제작 | 운영(Argo) |
| `bench-vllm.json` | `persona-bench-vllm` | 측정 환경 vLLM의 TTFT·TPOT·처리량·n-gram 수락률 | 자체 제작 | 측정 환경(플랫폼 사본) |

- 운영 대시보드 4개는 `scripts/build_dashboards.py`가 원본에서 만든다. **JSON을 직접 고치지 않고 빌더를 고친다.**
- `bench-vllm.json`은 빌더가 만들지 않으며 JSON을 직접 고친다. 측정 지표는 이름이 `bench_vllm:*`라 운영 지표와 섞이지 않는다.
- GPU 대시보드의 instance 기본값(전체)은 운영 GPU와 측정 GPU를 합쳐 보여 준다. 측정 중에는 instance를 골라서 본다.

## 읽는 순서
1. `PROVENANCE.md` — 원본 ID·revision·sha256·라이선스·수정 내역
2. `METRICS.md`, `metrics-catalog.json` — 지표 대응표(지원·미지원·배포 후 확인)
3. `EXPERIMENTS.md` — 실험별 관측 대응표와 해석 금지 항목

## 만들고 검사하는 방법
```sh
python scripts/build_dashboards.py            # 원본을 받아(sha256 확인) 운영 대시보드 정본을 다시 만든다
python scripts/build_dashboards.py --check    # 커밋된 정본이 재생성 결과와 같은지
python scripts/check_dashboards.py            # JSON·UID·패널 ID·datasource·지표 이름·금지 패턴
# 측정 대시보드를 바꾸면 플랫폼의 측정 환경 사본을 갱신한다
python scripts/check_dashboards.py --export ../persona-platform/kustomize/overlays/bench/environment
```

## 이 대시보드로 알 수 없는 것
Prometheus 수집 간격(30초)보다 짧은 사건은 대시보드만으로 정확히 잴 수 없다. 클라이언트 시각, 프로세스 기록,
DB 상태 확인을 함께 남긴다. 실제 Grafana 로딩·쿼리 결과·화면은 배포 후 확인한다.
