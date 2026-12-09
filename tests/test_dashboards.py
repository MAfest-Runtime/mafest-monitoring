"""대시보드 정본 검사기의 핵심 회귀. 합성 입력만 쓰고 Grafana·Prometheus 는 부르지 않는다.

검사하는 규칙
- 커밋된 정본은 검사를 통과하고 빌더 결과와 같다.
- 없는 지표·`or vector(0)`·`le` 없는 분위수·패널 ID 충돌·잘못된 datasource·`__inputs` 는 거부한다.
- 측정 대시보드 사본은 정본과 같아야 하고, 변조나 매니페스트 불일치는 거부한다.
- 운영 대시보드는 사본을 만들지 않는다(플랫폼 Argo 가 이 레포를 직접 읽는다).
- 원본의 sha256 이 검토한 값과 다르면 빌드하지 않는다.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_dashboards as checker  # noqa: E402
import dashboards_common  # noqa: E402
from dashboards_common import BENCH_DASHBOARD_UIDS, DASHBOARDS, load  # noqa: E402


def _known() -> tuple[set[str], set[str]]:
    return checker.catalog_names()


def _problems(name: str, document: dict[str, Any]) -> list[str]:
    known, banned = _known()
    return checker.check_dashboard(name, document, known, banned)


def _canonical(name: str = "mafest-service") -> dict[str, Any]:
    return copy.deepcopy(load(DASHBOARDS / f"{name}.json"))


def _first_target(document: dict[str, Any]) -> dict[str, Any]:
    for panel in checker.iter_panels(document["panels"]):
        if panel.get("targets"):
            return panel["targets"][0]  # type: ignore[no-any-return]
    raise AssertionError("target 이 있는 패널이 없다")


def test_committed_dashboards_pass_every_check():
    assert checker.check_canonical() == []


def test_metric_names_ignore_labels_functions_ranges_and_by_clauses():
    expr = (
        "histogram_quantile(0.95, sum by (le, pool) "
        '(rate(mafest_db_pool_borrow_wait_seconds_bucket{job=~"$job", pool="main"}'
        "[$__rate_interval])))"
    )

    assert checker.metric_names(expr) == {"mafest_db_pool_borrow_wait_seconds_bucket"}


def test_variable_queries_contribute_only_the_metric_not_the_label():
    variable = {
        "query": {"query": 'label_values(vllm:num_requests_running{job=~"$job"}, model_name)'}
    }

    assert checker.variable_metrics(variable) == {"vllm:num_requests_running"}
    assert checker.variable_metrics({"query": "label_values(gpu)"}) == set()


@pytest.mark.parametrize(
    "expr, fragment",
    [
        ("sum(vllm:gpu_cache_usage_perc)", "현재 환경에 없는 지표"),
        ("sum(mafest_unknown_total)", "metrics-catalog.json 에 없는"),
        ("sum(mafest_llm_calls_total) or vector(0)", "or vector("),
        ('sum(vllm:request_success_total{job="vllm-service"})', "vllm-service"),
        (
            "histogram_quantile(0.95, sum by (endpoint) "
            "(rate(mafest_http_request_duration_seconds_bucket[1m])))",
            "sum by (le",
        ),
    ],
)
def test_bad_queries_are_rejected(expr, fragment):
    document = _canonical()
    _first_target(document)["expr"] = expr

    problems = _problems("mafest-service", document)

    assert any(fragment in problem for problem in problems)


def test_duplicate_panel_ids_are_rejected():
    document = _canonical()
    document["panels"][1]["id"] = document["panels"][0]["id"]

    assert any("패널 ID 충돌" in problem for problem in _problems("mafest-service", document))


@pytest.mark.parametrize(
    "mutate, fragment",
    [
        (lambda d: d.update(__inputs=[{"name": "DS_PROMETHEUS"}]), "__inputs"),
        (lambda d: d.update(uid="other"), "uid"),
        (lambda d: d.update(refresh="1m"), "새로고침"),
        (
            lambda d: d["panels"][1].update(datasource={"type": "prometheus", "uid": "Prometheus"}),
            "datasource",
        ),
        (lambda d: d["panels"][1].update(datasource="${DS_PROMETHEUS}"), "DS_"),
    ],
)
def test_structural_defects_are_rejected(mutate, fragment):
    document = _canonical()
    mutate(document)

    assert any(fragment in problem for problem in _problems("mafest-service", document))


def test_export_matches_and_tampering_is_detected(tmp_path):
    checker.export(tmp_path)
    assert checker.check_export(tmp_path) == []

    (tmp_path / "bench-vllm.json").write_text("{}", encoding="utf-8")
    problems = checker.check_export(tmp_path)
    assert any("정본과 다르다" in problem for problem in problems)


def test_export_manifest_mismatch_is_detected(tmp_path):
    checker.export(tmp_path)
    manifest = tmp_path / "SOURCE.sha256"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    first = lines[0]
    lines[0] = ("0" if first[0] != "0" else "1") + first[1:]  # 해시 첫 글자만 바꾼다
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert any("SOURCE.sha256" in problem for problem in checker.check_export(tmp_path))


def test_export_writes_only_the_bench_dashboard(tmp_path):
    checker.export(tmp_path)

    assert {path.name for path in tmp_path.glob("*.json")} == {
        f"{name}.json" for name in BENCH_DASHBOARD_UIDS
    }


def test_upstream_with_unreviewed_bytes_is_rejected(tmp_path, monkeypatch):
    # 받아 둔 원본이 바뀌었으면(다른 revision, 손상) 그 바이트로 정본을 만들지 않는다.
    monkeypatch.setattr(dashboards_common, "UPSTREAM", tmp_path)
    (tmp_path / "dcgm-12239-r2.json").write_bytes(b"{}")

    with pytest.raises(ValueError, match="sha256"):
        dashboards_common.read_upstream("dcgm-12239-r2")


def _panel(name: str, panel_id: int) -> dict[str, Any]:
    document = load(DASHBOARDS / f"{name}.json")
    return next(p for p in checker.iter_panels(document["panels"]) if p["id"] == panel_id)


def test_vllm_up_panel_selects_only_the_vllm_targets():
    panel = _panel("vllm-serving", 101)
    expr = panel["targets"][0]["expr"]
    variables = {v["name"]: v for v in load(DASHBOARDS / "vllm-serving.json")["templating"]["list"]}

    assert 'namespace="persona-inference"' in expr and "persona-vllm-" in expr
    assert "up{" in str(
        variables["job"]["query"]["query"]
    )  # vLLM 지표가 사라져도 job 목록이 남는다


def test_up_without_a_target_condition_is_rejected():
    document = _canonical("vllm-serving")
    next(p for p in document["panels"] if p["id"] == 101)["targets"][0]["expr"] = (
        'min(up{job=~"$job"})'
    )

    assert any("up 은 대상 조건" in problem for problem in _problems("vllm-serving", document))


def test_cnpg_start_time_panel_is_not_called_failover():
    panel = _panel("postgres-cnpg", 338)

    assert "failover" not in panel["title"].lower() and "서버 시작" in panel["title"]
    assert "승격(failover) 증거가 아니다" in panel["description"]
    document = _canonical("postgres-cnpg")
    next(p for p in checker.iter_panels(document["panels"]) if p["id"] == 338)["title"] = (
        "Last failover"
    )
    assert any("Last failover" in problem for problem in _problems("postgres-cnpg", document))


def test_llm_error_ratio_fills_only_a_missing_numerator_from_existing_totals():
    expr = _panel("mafest-service", 12)["targets"][0]["expr"]
    total = 'sum by (feature) (rate(mafest_llm_calls_total{job=~"$job"}[$__rate_interval]))'

    # 분자가 없으면 (0 * 전체 호출률)로 채우고 분모는 같은 전체 호출률이다. 상수 벡터는 쓰지 않는다.
    assert f"or (0 * {total})" in expr and expr.endswith(f"/ {total}")
    assert "vector(" not in expr
