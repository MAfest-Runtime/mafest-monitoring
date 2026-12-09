"""Grafana 패널 JSON 도우미. 새로 만드는 패널만 쓴다(원본 패널은 변환 단계에서 고친다)."""

from __future__ import annotations

from typing import Any

from dashboards_common import DS

Panel = dict[str, Any]


def target(expr: str, legend: str = "", ref: str = "A", *, instant: bool = False) -> Panel:
    return {
        "datasource": DS,
        "editorMode": "code",
        "expr": expr,
        "instant": instant,
        "legendFormat": legend,
        "range": not instant,
        "refId": ref,
    }


def _pos(x: int, y: int, w: int, h: int) -> dict[str, int]:
    return {"x": x, "y": y, "w": w, "h": h}


def timeseries(
    panel_id: int,
    title: str,
    description: str,
    targets: list[Panel],
    *,
    unit: str = "short",
    x: int,
    y: int,
    w: int = 12,
    h: int = 8,
    minimum: float | None = None,
    maximum: float | None = None,
    stack: bool = False,
) -> Panel:
    defaults: Panel = {
        "color": {"mode": "palette-classic"},
        "custom": {
            "drawStyle": "line",
            "lineWidth": 1,
            "fillOpacity": 10 if stack else 0,
            "showPoints": "never",
            "spanNulls": False,
            "stacking": {"group": "A", "mode": "normal" if stack else "none"},
        },
        "unit": unit,
    }
    if minimum is not None:
        defaults["min"] = minimum
    if maximum is not None:
        defaults["max"] = maximum
    return {
        "datasource": DS,
        "description": description,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "gridPos": _pos(x, y, w, h),
        "id": panel_id,
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
        "targets": targets,
        "title": title,
        "type": "timeseries",
    }


def stat(
    panel_id: int,
    title: str,
    description: str,
    expr: str,
    *,
    unit: str = "short",
    x: int,
    y: int,
    w: int = 6,
    h: int = 4,
    mappings: list[Panel] | None = None,
    steps: list[Panel] | None = None,
    legend: str = "",
) -> Panel:
    return {
        "datasource": DS,
        "description": description,
        "fieldConfig": {
            "defaults": {
                "color": {"mode": "thresholds"},
                "mappings": mappings or [],
                "thresholds": {
                    "mode": "absolute",
                    "steps": steps or [{"color": "blue", "value": None}],
                },
                "unit": unit,
            },
            "overrides": [],
        },
        "gridPos": _pos(x, y, w, h),
        "id": panel_id,
        "options": {
            "colorMode": "value",
            "graphMode": "none",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "textMode": "auto",
        },
        "targets": [target(expr, legend, instant=True)],
        "title": title,
        "type": "stat",
    }


def text(
    panel_id: int, title: str, content: str, *, x: int, y: int, w: int = 24, h: int = 4
) -> Panel:
    return {
        "gridPos": _pos(x, y, w, h),
        "id": panel_id,
        "options": {"content": content, "mode": "markdown"},
        "title": title,
        "type": "text",
    }


def row(panel_id: int, title: str, y: int) -> Panel:
    return {
        "collapsed": False,
        "gridPos": _pos(0, y, 24, 1),
        "id": panel_id,
        "panels": [],
        "title": title,
        "type": "row",
    }


def quantiles(
    metric: str, selector: str, *, group: str = "", quants: tuple[float, ...] = (0.5, 0.95)
) -> list[Panel]:
    """histogram 분위수 target 묶음. bucket 은 `le` 와 구분 라벨 기준으로 합산한다."""
    by = f"le, {group}" if group else "le"
    suffix = " {{" + group + "}}" if group else ""
    out = []
    for index, quant in enumerate(quants):
        expr = (
            f"histogram_quantile({quant}, sum by ({by}) "
            f"(rate({metric}_bucket{{{selector}}}[$__rate_interval])))"
        )
        out.append(target(expr, f"p{int(quant * 100)}{suffix}", chr(ord("A") + index)))
    return out


def query_variable(
    name: str,
    label: str,
    query: str,
    *,
    multi: bool = False,
    include_all: bool = False,
    default: str | None = None,
) -> Panel:
    variable: Panel = {
        "datasource": DS,
        "definition": query,
        "hide": 0,
        "includeAll": include_all,
        "label": label,
        "multi": multi,
        "name": name,
        "options": [],
        "query": {"query": query, "refId": f"{name}-query"},
        "refresh": 2,
        "regex": "",
        "skipUrlSync": False,
        "sort": 1,
        "type": "query",
    }
    if include_all:
        variable["allValue"] = ".*"
    if default is not None:
        variable["current"] = {"selected": True, "text": default, "value": default}
    return variable


def dashboard_shell(uid: str, title: str, description: str, tags: list[str]) -> Panel:
    """공통 대시보드 머리: 기본 30분·새로고침 30초, 실험 annotation, 고정 UID."""
    return {
        "annotations": {
            "list": [
                {
                    "builtIn": 1,
                    "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                    "enable": True,
                    "hide": True,
                    "iconColor": "rgba(0, 211, 255, 1)",
                    "name": "Annotations & Alerts",
                    "type": "dashboard",
                },
                {
                    "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                    "enable": True,
                    "iconColor": "orange",
                    "name": "실험 구간·장애 주입·설정 변경",
                    "target": {
                        "limit": 100,
                        "matchAny": False,
                        "tags": ["experiment"],
                        "type": "tags",
                    },
                },
            ]
        },
        "description": description,
        "editable": True,
        "fiscalYearStartMonth": 0,
        "graphTooltip": 1,
        "id": None,
        "links": [],
        "liveNow": False,
        "refresh": "30s",
        "schemaVersion": 39,
        "style": "dark",
        "tags": tags,
        "time": {"from": "now-30m", "to": "now"},
        "timepicker": {},
        "timezone": "utc",
        "title": title,
        "uid": uid,
        "version": 1,
        "weekStart": "",
    }
