"""플랫폼 Argo 가 렌더할 배포 묶음(루트 kustomization.yaml)을 검사한다. 클러스터를 호출하지 않는다.

    python scripts/check_deploy.py

main 에 merge 한 내용이 다음 수동 Sync 때 그대로 운영에 들어가므로(docs/adr/0001),
렌더 결과가 기존 운영 자원과 같은 이름·label 을 유지하는지 여기서 막는다.
렌더 성공은 Grafana 로딩이나 쿼리 결과의 증거가 아니다.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dashboards_common import BENCH_DASHBOARD_UIDS, DASHBOARD_UIDS, DASHBOARDS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
# ConfigMap 한도(1MiB)에서 metadata 몫을 남긴다.
CONFIGMAP_DATA_LIMIT_BYTES = 900_000


def render() -> list[dict[str, Any]]:
    output = subprocess.run(
        ["kubectl", "kustomize", str(ROOT)], check=True, capture_output=True, text=True
    ).stdout
    return [item for item in yaml.safe_load_all(output) if item]


def check(resources: list[dict[str, Any]]) -> list[str]:
    problems: list[str] = []
    kinds = sorted(f"{item['kind']}/{item['metadata']['name']}" for item in resources)
    expected = sorted(
        [f"ConfigMap/persona-dashboard-{name}" for name in DASHBOARD_UIDS]
        + ["PrometheusRule/gate4-alerts"]
    )
    if kinds != expected:
        problems.append(f"렌더 자원이 기대와 다르다: {kinds}")
    for item in resources:
        name = f"{item['kind']}/{item['metadata']['name']}"
        if item["metadata"].get("namespace") != "monitoring":
            problems.append(f"{name}: monitoring namespace 가 아니다")
        labels = item["metadata"].get("labels", {})
        if item["kind"] == "ConfigMap":
            if labels.get("grafana_dashboard") != "1":
                problems.append(f"{name}: grafana_dashboard=1 label 이 없다(Grafana 미로딩)")
            data = item.get("data", {})
            dashboard = item["metadata"]["name"].removeprefix("persona-dashboard-")
            source = (DASHBOARDS / f"{dashboard}.json").read_text(encoding="utf-8")
            if data.get(f"{dashboard}.json") != source:
                problems.append(f"{name}: 내용이 dashboards/{dashboard}.json 과 다르다")
            if len("".join(data.values()).encode()) > CONFIGMAP_DATA_LIMIT_BYTES:
                problems.append(f"{name}: ConfigMap 크기 한도에 가깝다")
        if item["kind"] == "PrometheusRule" and labels.get("release") != "monitoring-stack":
            problems.append(f"{name}: release=monitoring-stack label 이 없다(Prometheus 미로딩)")
    for name in BENCH_DASHBOARD_UIDS:
        if any(item["metadata"]["name"] == f"persona-dashboard-{name}" for item in resources):
            problems.append(f"{name}: 측정 대시보드는 운영 배포 묶음에 넣지 않는다")
    return problems


def main() -> int:
    problems = check(render())
    for problem in problems:
        print(f"[배포 묶음] {problem}", file=sys.stderr)
    if problems:
        return 1
    print("배포 묶음 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
