"""대시보드 정본 JSON 의 정합성 검사와 측정 대시보드 사본(mafest-platform) 생성·일치 확인.

    python scripts/check_dashboards.py                       # 정본 검사
    python scripts/check_dashboards.py --export DIR          # 측정 대시보드 사본·SOURCE.sha256
    python scripts/check_dashboards.py --check-export DIR    # 측정 대시보드 사본 일치 확인

검사 항목: JSON 문법, UID·패널 ID 충돌, datasource 참조, `__inputs`/`${DS_*}` 부재,
기본 시간 범위·새로고침, PromQL 의 지표 이름(`metrics-catalog.json`),
금지 패턴(없는 지표·`or vector(0)`·`le` 없는 histogram_quantile),
운영 대시보드 정본이 빌더 결과와 같은지(원본의 sha256 은 빌더가 받을 때 확인한다).

운영 대시보드는 플랫폼의 Argo 가 이 레포를 직접 읽으므로 사본이 없다.
측정 대시보드만 플랫폼의 측정 환경 overlay 에 사본으로 둔다(docs/adr/0001).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import build_dashboards
from dashboards_common import (
    ALL_DASHBOARD_UIDS,
    BENCH_DASHBOARD_UIDS,
    DASHBOARDS,
    load,
)

ALLOWED_DATASOURCES = (
    {"type": "prometheus", "uid": "prometheus"},
    {"type": "__expr__", "uid": "__expr__"},
    {"type": "grafana", "uid": "-- Grafana --"},
    {"type": "datasource", "uid": "grafana"},
)
PROMQL_WORDS = {
    "by", "without", "bool", "on", "ignoring", "and", "or", "unless", "offset", "le", "inf", "nan",
    "group_left", "group_right", "sum", "min", "max", "avg", "count", "stddev", "stdvar", "topk",
    "bottomk", "quantile", "group", "OR", "AND",
}  # fmt: skip
FORBIDDEN_TITLES = {
    "Last failover": "서버 시작 시각이며 승격 증거가 아니다 — 제목을 사실대로 바꾼다",
}
FORBIDDEN_TEXT = (
    ("or vector(", "`or vector(0)` 는 장애·미수집을 숨긴다"),
    ('job="vllm-service"', "원본의 고정 job 이름이다"),
    ("request_id", "요청 ID 는 Prometheus 라벨/쿼리에 쓰지 않는다"),
)


def iter_panels(panels: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for panel in panels:
        yield panel
        yield from iter_panels(panel.get("panels") or [])


def iter_exprs(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        expr = node.get("expr")
        if isinstance(expr, str):
            yield expr
        for value in node.values():
            yield from iter_exprs(value)
    elif isinstance(node, list):
        for item in node:
            yield from iter_exprs(item)


def iter_datasources(node: Any) -> Iterator[Any]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "datasource":
                yield value
            else:
                yield from iter_datasources(value)
    elif isinstance(node, list):
        for item in node:
            yield from iter_datasources(item)


def metric_names(expr: str) -> set[str]:
    """PromQL 식에서 지표 이름만 뽑는다(문자열·라벨 매처·범위·집계 라벨 목록·함수 이름 제외)."""
    text = re.sub(r'"(?:[^"\\]|\\.)*"', '""', expr)
    text = re.sub(r"\$\{?\w+\}?", "", text)
    text = re.sub(r"\[[^\]]*\]", "", text)
    text = re.sub(r"\{[^{}]*\}", "", text)
    text = re.sub(r"\b(by|without|on|ignoring|group_left|group_right)\s*\([^)]*\)", "", text)
    names = set()
    for match in re.finditer(r"[A-Za-z_:][A-Za-z0-9_:]*", text):
        name = match.group(0)
        if text[match.end() : match.end() + 1] == "(" or name in PROMQL_WORDS:
            continue
        names.add(name)
    return names


def variable_metrics(variable: dict[str, Any]) -> set[str]:
    """`label_values(지표{..}, 라벨)` 변수 질의에서 지표 이름을 뽑는다."""
    query = variable.get("query")
    text = query.get("query") if isinstance(query, dict) else query
    if not isinstance(text, str):
        return set()
    match = re.fullmatch(r"\s*label_values\((.*)\)\s*", text, re.S)
    if not match:
        return metric_names(text)
    inner = match.group(1)
    if "," not in inner:
        return set()  # label_values(라벨) 형태
    return metric_names(inner.rsplit(",", 1)[0])


def catalog_names() -> tuple[set[str], set[str]]:
    catalog = load(DASHBOARDS / "metrics-catalog.json")
    return set(catalog["metrics"]), set(catalog["unsupported"])


def check_histograms(expr: str) -> bool:
    """histogram_quantile 이 `le` 로 묶은 합산(`sum by (le, …)`)을 쓰는가."""
    for match in re.finditer(r"histogram_quantile\(", expr):
        tail = expr[match.end() :]
        found = re.search(r"sum\s+by\s*\(([^)]*)\)", tail)
        if not found or "le" not in {part.strip() for part in found.group(1).split(",")}:
            return False
    return True


def check_dashboard(
    name: str, document: dict[str, Any], known: set[str], banned: set[str]
) -> list[str]:
    problems: list[str] = []
    where = f"{name}.json"
    if "__inputs" in document:
        problems.append(f"{where}: __inputs 가 남아 있다(자동 로딩이 깨진다)")
    if document.get("uid") != ALL_DASHBOARD_UIDS[name]:
        problems.append(f"{where}: uid 가 고정값 {ALL_DASHBOARD_UIDS[name]!r} 이 아니다")
    if document.get("time", {}).get("from") != "now-30m" or document.get("refresh") != "30s":
        problems.append(f"{where}: 기본 시간 범위 30분·새로고침 30초가 아니다")
    if not document.get("title"):
        problems.append(f"{where}: 제목이 없다")
    text = json.dumps(document, ensure_ascii=False)
    if "${DS_" in text:
        problems.append(f"{where}: ${{DS_*}} 참조가 남아 있다")
    for source in iter_datasources(document):
        if source is not None and source not in ALLOWED_DATASOURCES:
            problems.append(f"{where}: 허용되지 않은 datasource 참조 {source!r}")
    ids = [panel["id"] for panel in iter_panels(document.get("panels", []))]
    duplicated = sorted({panel_id for panel_id in ids if ids.count(panel_id) > 1})
    if duplicated:
        problems.append(f"{where}: 패널 ID 충돌 {duplicated}")
    exprs = list(iter_exprs(document.get("panels", [])))
    for fragment, reason in FORBIDDEN_TEXT:
        if any(fragment in expr for expr in exprs):
            problems.append(f"{where}: 금지 패턴 {fragment!r} — {reason}")
    for panel in iter_panels(document.get("panels", [])):
        if panel.get("title") in FORBIDDEN_TITLES:
            problems.append(
                f"{where}: 패널 제목 {panel['title']!r} — {FORBIDDEN_TITLES[panel['title']]}"
            )
    for expr in exprs:
        for match in re.finditer(r"\bup\s*\{([^}]*)\}", expr):
            if "namespace" not in match.group(1):
                problems.append(
                    f"{where}: up 은 대상 조건(namespace)이 필요하다 "
                    "— job 만으로는 다른 exporter 가 섞인다"
                )
    if not all(check_histograms(expr) for expr in exprs):
        problems.append(f"{where}: histogram_quantile 은 sum by (le, …) 로 합산해야 한다")
    used: set[str] = set()
    for expr in exprs:
        used |= metric_names(expr)
    for variable in document.get("templating", {}).get("list", []):
        used |= variable_metrics(variable)
    for metric in sorted(used):
        if metric in banned:
            problems.append(f"{where}: 현재 환경에 없는 지표 {metric}")
        elif metric not in known:
            problems.append(f"{where}: metrics-catalog.json 에 없는 지표 {metric}")
    return problems


def check_canonical() -> list[str]:
    problems: list[str] = []
    known, banned = catalog_names()
    for name in ALL_DASHBOARD_UIDS:
        path = DASHBOARDS / f"{name}.json"
        try:
            document = load(path)
        except (OSError, ValueError) as error:
            problems.append(f"{path.name}: 읽을 수 없다 ({error})")
            continue
        problems += check_dashboard(name, document, known, banned)
    uids = [
        load(DASHBOARDS / f"{name}.json").get("uid")
        for name in ALL_DASHBOARD_UIDS
        if (DASHBOARDS / f"{name}.json").exists()
    ]
    if len(set(uids)) != len(uids):
        problems.append("대시보드 UID 가 서로 충돌한다")
    for name, content in build_dashboards.outputs().items():
        path = DASHBOARDS / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            problems.append(f"{name}: 빌더(build_dashboards.py) 결과와 다르다")
    return problems


def export(destination: Path) -> None:
    """측정 대시보드 정본을 사본으로 복사하고 SOURCE.sha256 을 쓴다(정렬된 `해시  파일` 형식)."""
    destination.mkdir(parents=True, exist_ok=True)
    lines = []
    for name in sorted(BENCH_DASHBOARD_UIDS):
        raw = (DASHBOARDS / f"{name}.json").read_bytes()
        (destination / f"{name}.json").write_bytes(raw)
        lines.append(f"{hashlib.sha256(raw).hexdigest()}  {name}.json")
    (destination / "SOURCE.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


def check_export(destination: Path) -> list[str]:
    problems = []
    manifest = destination / "SOURCE.sha256"
    expected = {}
    if manifest.exists():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            digest, _, file_name = line.partition("  ")
            expected[file_name] = digest
    for name in sorted(BENCH_DASHBOARD_UIDS):
        file_name = f"{name}.json"
        canonical = hashlib.sha256((DASHBOARDS / file_name).read_bytes()).hexdigest()
        copy = destination / file_name
        if not copy.exists():
            problems.append(f"{file_name}: 측정 대시보드 사본이 없다")
        elif hashlib.sha256(copy.read_bytes()).hexdigest() != canonical:
            problems.append(f"{file_name}: 측정 대시보드 사본이 정본과 다르다")
        if expected.get(file_name) != canonical:
            problems.append(f"{file_name}: SOURCE.sha256 이 정본과 다르다")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, metavar="DIR")
    parser.add_argument("--check-export", type=Path, metavar="DIR")
    args = parser.parse_args(argv)
    if args.export:
        export(args.export)
        print(f"측정 대시보드 사본을 만들었다: {args.export}")
        return 0
    problems = check_export(args.check_export) if args.check_export else check_canonical()
    for problem in problems:
        print(f"[대시보드] {problem}", file=sys.stderr)
    if problems:
        return 1
    print("측정 대시보드 사본이 정본과 같다" if args.check_export else "대시보드 정본 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
