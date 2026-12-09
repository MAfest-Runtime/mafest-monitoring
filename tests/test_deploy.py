"""배포 묶음 검사의 핵심 회귀. kubectl 을 부르지 않고 합성 렌더 결과만 넣는다.

검사하는 규칙
- Grafana 가 읽는 label 이 빠진 대시보드 ConfigMap 은 거부한다.
- 측정 대시보드가 운영 배포 묶음에 들어오면 거부한다.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_deploy  # noqa: E402
from dashboards_common import DASHBOARD_UIDS, DASHBOARDS  # noqa: E402


def _dashboard_map(name: str) -> dict[str, Any]:
    return {
        "kind": "ConfigMap",
        "metadata": {
            "name": f"persona-dashboard-{name}",
            "namespace": "monitoring",
            "labels": {"grafana_dashboard": "1"},
        },
        "data": {f"{name}.json": (DASHBOARDS / f"{name}.json").read_text(encoding="utf-8")},
    }


def _rendered() -> list[dict[str, Any]]:
    rule = {
        "kind": "PrometheusRule",
        "metadata": {
            "name": "gate4-alerts",
            "namespace": "monitoring",
            "labels": {"release": "monitoring-stack"},
        },
    }
    return [_dashboard_map(name) for name in DASHBOARD_UIDS] + [rule]


def test_expected_bundle_passes():
    assert check_deploy.check(_rendered()) == []


def test_dashboard_without_grafana_label_is_rejected():
    resources = _rendered()
    resources[0]["metadata"]["labels"] = {}

    assert any("grafana_dashboard" in problem for problem in check_deploy.check(resources))


def test_bench_dashboard_in_the_operational_bundle_is_rejected():
    resources = _rendered() + [_dashboard_map("bench-vllm")]

    assert any("측정 대시보드" in problem for problem in check_deploy.check(resources))
