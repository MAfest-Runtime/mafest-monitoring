# mafest-monitoring

MAFEST 서비스와 플랫폼의 **대시보드와 알림 규칙 정본**이다. 용어는 [GLOSSARY.md](GLOSSARY.md), 이 레포를 둔 이유와
대가는 [ADR 0001](docs/adr/0001-monitoring-repo-owns-dashboards-and-alerts.md)에 있다.

| 경로 | 내용 |
| --- | --- |
| `dashboards/` | Grafana 대시보드 정본, 출처·지표·실험 대응표 |
| `rules/alerting/` | Prometheus 알림 규칙(PrometheusRule) |
| `rules/tests/` | promtool 단위 시험(합성 시계열) |
| `kustomization.yaml` | 플랫폼 Argo가 렌더하는 운영 배포 묶음 |
| `scripts/`, `tests/` | 빌더와 검사, 회귀 테스트 |

## 경계

- **이 레포:** 무엇을 보여 주고 언제 알릴지(대시보드, 알림 규칙).
- **mafest-platform:** 무엇을 수집하고 어떻게 배포할지(PodMonitor·ServiceMonitor, monitoring-stack·DCGM Helm values, Argo).
- **persona-ops-lab:** 실험 절차, 부하 도구, 실험 기록.

## 배포

플랫폼의 `monitoring-stack` Argo Application이 이 레포 **main**의 루트 `kustomization.yaml`을 직접 렌더한다.
Sync는 플랫폼에서 사람이 수동으로 한다. **main에 merge한 변경은 다음 Sync 때 그대로 운영 Grafana와 Prometheus에 들어간다.**
플랫폼의 승인 SHA 점검이 이 레포를 막지 못하므로 PR 검사가 유일한 관문이다. main은 검사 통과와 PR을 필수로 보호한다.

측정 대시보드(`dashboards/bench-vllm.json`)는 예외다. 측정 환경은 Argo 밖이라 플랫폼의 측정 환경 overlay에 사본으로 둔다.

## 검사

```sh
python -m pip install "pytest>=8.3,<9" "pyyaml>=6,<7" "ruff>=0.9,<1"
ruff check . && ruff format --check .
python scripts/build_dashboards.py --check   # 원본을 받는다(인터넷 필요)
python scripts/check_dashboards.py
python scripts/check_rules.py                # promtool 또는 docker 필요
python scripts/check_deploy.py               # kubectl 필요(로컬 Kustomize 렌더)
python -m pytest
```

검사 통과는 Grafana 로딩, 쿼리 결과, 규칙 발화의 증거가 아니다. 배포 후 확인한다.

## 지킬 것

- 공개 레포다. 대시보드와 규칙에 비밀값, 사용자 원문, 질문, 요청 ID, 내부 주소를 넣지 않는다.
- 원본 대시보드(grafana.com)는 라이선스를 확인하지 않아 Git에 넣지 않는다.
- Alertmanager는 꺼져 있다. 알림 규칙은 Prometheus UI의 Alerts에서만 보인다.
