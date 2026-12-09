"""고정한 원본 대시보드를 현재 환경에 맞게 변환해 운영 대시보드 정본 JSON 을 만든다.

    python scripts/build_dashboards.py           # dashboards/*.json 과 provenance.json 을 쓴다
    python scripts/build_dashboards.py --check   # 커밋된 파일이 재생성 결과와 같은지 확인한다

변환 규칙은 이 파일에 모여 있다(수정 내역의 정본). 원본은 검토한 revision 의 주소와 sha256 으로 고정한다.
원본 파일은 Git 에 넣지 않고, 처음 실행할 때 받아 `dashboards/upstream/` 에 저장한다(dashboards_common.read_upstream).
측정 대시보드(bench-vllm.json)는 이 빌더가 만들지 않는다.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import sys
from typing import Any

from dashboards_common import (
    DASHBOARD_UIDS,
    DASHBOARDS,
    DS,
    DS_EXPR,
    UPSTREAM_FILES,
    UPSTREAM_SOURCES,
    dumps,
    load_upstream,
    read_upstream,
)
from dashboards_panels import (
    Panel,
    dashboard_shell,
    quantiles,
    query_variable,
    row,
    stat,
    target,
    text,
    timeseries,
)

TAGS = ["persona-experiment"]


# ── 공통 변환 ────────────────────────────────────────────────────────────────


def retarget(node: Any) -> Any:
    """원본의 datasource 참조(고정 uid·`${DS_*}`)를 현재 Prometheus datasource 로 바꾼다."""
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key == "datasource":
                node[key] = _datasource(value)
            else:
                retarget(value)
    elif isinstance(node, list):
        for item in node:
            retarget(item)
    return node


def _datasource(value: Any) -> Any:
    uid = value.get("uid") if isinstance(value, dict) else value
    if uid == "${DS_EXPRESSION}":
        return dict(DS_EXPR)
    if uid in ("Prometheus", "${DS_PROMETHEUS}", "prometheus") or value == "${DS_PROMETHEUS}":
        return dict(DS)
    return value


def with_targets(panel: Panel, targets: list[Panel], title: str, description: str) -> Panel:
    panel = copy.deepcopy(panel)
    panel["targets"] = targets
    panel["title"] = title
    panel["description"] = description
    return panel


def place(panel: Panel, x: int, y: int, w: int = 12, h: int = 8) -> Panel:
    panel["gridPos"] = {"x": x, "y": y, "w": w, "h": h}
    return panel


# ── vLLM (Grafana 23991 revision 3) ──────────────────────────────────────────

VLLM_SEL = 'job=~"$job", model_name=~"$model_name"'
#: vLLM 수집 대상(PodMonitor persona-vllm)을 안정적으로 고르는 조건. "전체" job 을 골라도 다른 exporter 의 up 이
#: 섞이지 않고, vLLM 지표가 사라지는 장애에서도 up 은 관측된다. Pod 이름·IP 는 고정하지 않는다.
VLLM_TARGET = 'namespace="persona-inference", pod=~"persona-vllm-.*"'
VLLM_NOTE = (
    "vLLM v0.29.0 소스(vllm/v1/metrics/loggers.py)의 지표 이름을 기준으로 맞췄다. "
    "실제 표본은 배포 후 Prometheus 에서 확인한다."
)


def _vllm_hist(
    metric: str,
    title: str,
    description: str,
    base: Panel,
    *,
    unit: str = "s",
    panel_id: int | None = None,
) -> Panel:
    targets = quantiles(f"vllm:{metric}", VLLM_SEL, quants=(0.5, 0.9, 0.95, 0.99))
    average = (
        f"sum(rate(vllm:{metric}_sum{{{VLLM_SEL}}}[$__rate_interval])) / "
        f"sum(rate(vllm:{metric}_count{{{VLLM_SEL}}}[$__rate_interval]))"
    )
    targets.append(target(average, "평균", "E"))
    panel = with_targets(base, targets, title, description)
    panel["fieldConfig"]["defaults"]["unit"] = unit
    if panel_id is not None:
        panel["id"] = panel_id
    return panel


def build_vllm() -> Panel:
    upstream = load_upstream("vllm-23991-r3")
    by_id = {p["id"]: p for p in upstream["panels"]}
    shell = dashboard_shell(
        DASHBOARD_UIDS["vllm-serving"],
        "vLLM 서빙 (TTFT·처리량·대기열·KV·캐시)",
        "Grafana 커뮤니티 대시보드 23991 revision 3 을 현재 환경(vLLM v0.29.0, "
        "persona-inference)에 맞게 고친 것이다. 출처와 수정 내역은 dashboards/PROVENANCE.md. "
        + VLLM_NOTE,
        TAGS + ["vllm"],
    )
    shell["templating"] = {
        "list": [
            query_variable(
                "job",
                "수집 대상(job)",
                f"label_values(up{{{VLLM_TARGET}}}, job)",
                include_all=True,
            ),
            query_variable(
                "model_name",
                "모델",
                'label_values(vllm:num_requests_running{job=~"$job"}, model_name)',
                include_all=True,
            ),
        ]
    }
    panels: list[Panel] = []
    panels.append(
        stat(
            101,
            "수집 상태",
            "Prometheus 가 vLLM 대상(persona-inference 네임스페이스의 persona-vllm Pod)을 긁은 마지막 결과(up). "
            "vLLM 지표가 사라지는 장애에서도 관측된다. 대상이 없으면 값이 없다(0 으로 채우지 않는다).",
            f'min(up{{{VLLM_TARGET}, job=~"$job"}})',
            x=0,
            y=0,
            mappings=[
                {
                    "type": "value",
                    "options": {
                        "0": {"text": "수집 실패", "color": "red"},
                        "1": {"text": "정상", "color": "green"},
                    },
                }
            ],
        )
    )
    panels.append(
        stat(
            102,
            "실행 중 요청",
            "vllm:num_requests_running 합계. 엔진이 지금 처리 중인 요청이다.",
            f"sum(vllm:num_requests_running{{{VLLM_SEL}}})",
            x=6,
            y=0,
        )
    )
    panels.append(
        stat(
            103,
            "대기 중 요청 (vLLM 엔진)",
            "vllm:num_requests_waiting 합계. mafest API 의 검색 대기열(mafest_search_queue_*)과 다른 것이다.",
            f"sum(vllm:num_requests_waiting{{{VLLM_SEL}}})",
            x=12,
            y=0,
        )
    )
    panels.append(
        stat(
            104,
            "KV 캐시 사용률",
            "vllm:kv_cache_usage_perc 최댓값(0~1 을 퍼센트로 표시).",
            f"max(vllm:kv_cache_usage_perc{{{VLLM_SEL}}})",
            unit="percentunit",
            x=18,
            y=0,
            steps=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 0.8},
                {"color": "red", "value": 0.95},
            ],
        )
    )

    sched = with_targets(
        by_id[3],
        [
            target(f"vllm:num_requests_running{{{VLLM_SEL}}}", "실행 중 {{pod}}", "A"),
            target(f"vllm:num_requests_waiting{{{VLLM_SEL}}}", "대기 중 {{pod}}", "B"),
        ],
        "스케줄러 상태 (실행·대기)",
        "엔진 내부의 실행·대기 요청 수. 원본의 swapped 는 현재 vLLM 에 없어 제거했다.",
    )
    panels.append(place(sched, 0, 4))
    cache = with_targets(
        by_id[4],
        [target(f"vllm:kv_cache_usage_perc{{{VLLM_SEL}}}", "KV 캐시 {{pod}}", "A")],
        "KV 캐시 사용률",
        "vllm:kv_cache_usage_perc(0~1). 원본의 gpu_cache_usage_perc·cpu_cache_usage_perc 는 현재 vLLM 에 없어 바꾸거나 제거했다.",
    )
    cache["fieldConfig"]["defaults"]["max"] = 1
    panels.append(place(cache, 12, 4))
    panels.append(
        timeseries(
            105,
            "대기 사유별 대기 요청",
            "vllm:num_requests_waiting_by_reason. 사유 라벨 이름(reason)은 소스 문구 기준이라 배포 후 확인한다.",
            [
                target(
                    f"sum by (reason) (vllm:num_requests_waiting_by_reason{{{VLLM_SEL}}})",
                    "{{reason}}",
                )
            ],
            x=0,
            y=12,
        )
    )
    panels.append(
        timeseries(
            106,
            "선점(preemption)",
            "vllm:num_preemptions_total 증가율(초당). KV 가 모자라 요청이 밀려난 횟수다.",
            [
                target(
                    f"sum(rate(vllm:num_preemptions_total{{{VLLM_SEL}}}[$__rate_interval]))",
                    "preemptions/s",
                )
            ],
            x=12,
            y=12,
        )
    )
    panels.append(
        place(
            _vllm_hist(
                "time_to_first_token_seconds",
                "TTFT (첫 토큰까지 시간)",
                "vLLM 엔진 안에서 첫 토큰까지 걸린 시간. 브라우저의 첫 표·첫 문장 시간이 아니다.",
                by_id[5],
            ),
            0,
            20,
        )
    )
    panels.append(
        place(
            _vllm_hist(
                "request_time_per_output_token_seconds",
                "TPOT (출력 토큰당 시간)",
                "요청별 출력 토큰당 평균 시간. 원본의 time_per_output_token_seconds 대신 현재 이름을 쓴다.",
                by_id[10],
            ),
            12,
            20,
        )
    )
    panels.append(
        place(
            _vllm_hist(
                "e2e_request_latency_seconds",
                "E2E 요청 지연 (vLLM 엔진)",
                "엔진 기준 요청 전체 시간. mafest API 의 HTTP 시간과 구간이 다르다.",
                by_id[9],
            ),
            0,
            28,
        )
    )
    queue = _vllm_hist(
        "request_queue_time_seconds",
        "큐 대기 시간 (vLLM)",
        "요청이 엔진 대기열(WAITING)에서 보낸 시간.",
        by_id[9],
        panel_id=107,
    )
    panels.append(place(queue, 12, 28))
    panels.append(
        place(
            _vllm_hist(
                "request_prefill_time_seconds",
                "Prefill 시간",
                "프롬프트 처리(prefill) 단계 시간.",
                by_id[9],
                panel_id=108,
            ),
            0,
            36,
        )
    )
    panels.append(
        place(
            _vllm_hist(
                "inter_token_latency_seconds",
                "토큰 간 지연 (ITL)",
                "연속한 출력 토큰 사이의 지연.",
                by_id[10],
                panel_id=109,
            ),
            12,
            36,
        )
    )
    tokens = with_targets(
        by_id[8],
        [
            target(
                f"sum(rate(vllm:prompt_tokens_total{{{VLLM_SEL}}}[$__rate_interval]))",
                "입력 tokens/s",
                "A",
            ),
            target(
                f"sum(rate(vllm:generation_tokens_total{{{VLLM_SEL}}}[$__rate_interval]))",
                "출력 tokens/s",
                "B",
            ),
        ],
        "토큰 처리량",
        "입력(prompt)·출력(generation) 토큰 처리 속도. 품질을 만족한 처리량이 아니라 엔진이 처리한 양이다.",
    )
    panels.append(place(tokens, 0, 44))
    hits = f"sum(rate(vllm:prefix_cache_hits_total{{{VLLM_SEL}}}[$__rate_interval]))"
    queries = f"sum(rate(vllm:prefix_cache_queries_total{{{VLLM_SEL}}}[$__rate_interval]))"
    prefix = timeseries(
        110,
        "Prefix cache 적중률",
        "적중 토큰 / 조회 토큰. 조회가 없으면(분모 0) 값이 없다 — 0% 로 채우지 않는다.",
        [target(f"{hits} / {queries}", "적중률", "A")],
        unit="percentunit",
        x=12,
        y=44,
        maximum=1,
        minimum=0,
    )
    panels.append(prefix)
    per_min = with_targets(
        by_id[22],
        [
            target(
                f"sum(increase(vllm:e2e_request_latency_seconds_count{{{VLLM_SEL}}}[1m]))",
                "종료된 요청/분",
                "A",
            )
        ],
        "종료된 요청 수 (분당)",
        "E2E 히스토그램 count 의 분당 증가량. 종료 사유와 무관한 전체 종료 수다.",
    )
    panels.append(place(per_min, 0, 52))
    reasons = with_targets(
        by_id[21],
        [
            target(
                f"sum by (finished_reason) (increase(vllm:request_success_total{{{VLLM_SEL}}}[1m]))",
                "{{finished_reason}}",
                "A",
            )
        ],
        "종료 사유별 요청 수 (분당)",
        "vllm:request_success_total 은 이름과 달리 종료 사유(finished_reason)별 종료 수다. 전체를 '정상 답변 성공'으로 읽지 않는다.",
    )
    panels.append(place(reasons, 12, 52))
    for panel_id, metric, title, description, x in (
        (12, "request_prompt_tokens", "입력 길이 분포", "요청별 입력 토큰 수 분포.", 0),
        (13, "request_generation_tokens", "출력 길이 분포", "요청별 출력 토큰 수 분포.", 12),
    ):
        heat = copy.deepcopy(by_id[panel_id])
        heat["targets"][0]["expr"] = (
            f"sum by (le) (increase(vllm:{metric}_bucket{{{VLLM_SEL}}}[$__rate_interval]))"
        )
        heat["title"], heat["description"] = title, description
        panels.append(place(heat, x, 60))
    cumulative = with_targets(
        by_id[20],
        [
            target(
                f"sum by (finished_reason) (vllm:request_success_total{{{VLLM_SEL}}})",
                "{{finished_reason}}",
                "A",
            )
        ],
        "누적 종료 수 (종료 사유별)",
        "Pod 재시작이나 counter reset 이 있으면 값이 줄 수 있다. 증가 추이는 위 분당 패널을 본다.",
    )
    panels.append(place(cumulative, 0, 68))
    panels.append(
        text(
            111,
            "이 대시보드가 보지 않는 것",
            "- 원본의 **CPU 캐시·swapped** 지표(`cpu_cache_usage_perc`, `num_requests_swapped`)는 현재 vLLM 에 없어 제거했다.\n"
            "- **mafest API 의 검색 대기열**은 `mafest-service` 대시보드에 있다. 엔진 대기열과 다른 지표다.\n"
            "- 엔진 종료 요청 수는 mafest 품질 기준을 만족한 처리량이 아니다.\n"
            "- 공개 경로의 429 는 Traefik rate-limit 이며 GPU 포화가 아니다.",
            x=12,
            y=68,
            h=8,
        )
    )
    shell["panels"] = retarget(panels)
    return shell


# ── DCGM (Grafana 12239 revision 2) ──────────────────────────────────────────

DCGM_SEL = 'instance=~"$instance", gpu=~"$gpu"'


def build_dcgm() -> Panel:
    shell = dashboard_shell(
        DASHBOARD_UIDS["gpu-dcgm"],
        "GPU 자원 (DCGM)",
        "NVIDIA DCGM Exporter 대시보드 12239 revision 2 의 배치·패널을 유지하되 구형 graph 패널을 "
        "timeseries 로 옮기고, 현재 exporter 가 내는 지표만 표시한다. 출처는 dashboards/PROVENANCE.md.",
        TAGS + ["gpu", "dcgm"],
    )
    shell["templating"] = {
        "list": [
            query_variable(
                "instance",
                "대상(instance)",
                "label_values(DCGM_FI_DEV_GPU_UTIL, instance)",
                multi=True,
                include_all=True,
            ),
            query_variable(
                "gpu",
                "GPU",
                'label_values(DCGM_FI_DEV_GPU_UTIL{instance=~"$instance"}, gpu)',
                multi=True,
                include_all=True,
            ),
        ]
    }
    legend = "GPU {{gpu}}"
    panels: list[Panel] = [
        timeseries(
            12,
            "GPU 온도",
            "DCGM_FI_DEV_GPU_TEMP (섭씨).",
            [target(f"DCGM_FI_DEV_GPU_TEMP{{{DCGM_SEL}}}", legend)],
            unit="celsius",
            x=0,
            y=0,
            w=18,
        ),
        stat(
            14,
            "평균 온도",
            "선택한 GPU 의 평균 온도.",
            f"avg(DCGM_FI_DEV_GPU_TEMP{{{DCGM_SEL}}})",
            unit="celsius",
            x=18,
            y=0,
            w=6,
            h=8,
        ),
        timeseries(
            10,
            "GPU 전력",
            "DCGM_FI_DEV_POWER_USAGE (W).",
            [target(f"DCGM_FI_DEV_POWER_USAGE{{{DCGM_SEL}}}", legend)],
            unit="watt",
            x=0,
            y=8,
            w=18,
        ),
        stat(
            16,
            "전력 합계",
            "선택한 GPU 전력의 합. 청구 비용이 아니다.",
            f"sum(DCGM_FI_DEV_POWER_USAGE{{{DCGM_SEL}}})",
            unit="watt",
            x=18,
            y=8,
            w=6,
            h=8,
        ),
        timeseries(
            6,
            "GPU 사용률",
            "DCGM_FI_DEV_GPU_UTIL (0~100 퍼센트). KV 사용률(0~1)과 단위가 다르다.",
            [target(f"DCGM_FI_DEV_GPU_UTIL{{{DCGM_SEL}}}", legend)],
            unit="percent",
            x=0,
            y=16,
            minimum=0,
            maximum=100,
        ),
        timeseries(
            2,
            "SM 클럭",
            "DCGM_FI_DEV_SM_CLOCK (MHz → Hz 로 환산해 표시).",
            [target(f"DCGM_FI_DEV_SM_CLOCK{{{DCGM_SEL}}} * 1000000", legend)],
            unit="hertz",
            x=12,
            y=16,
        ),
        timeseries(
            18,
            "VRAM 사용·여유",
            "DCGM_FI_DEV_FB_USED / FB_FREE. 원본 단위는 MiB 이며 Grafana 단위도 mbytes(MiB)로 맞췄다.",
            [
                target(f"DCGM_FI_DEV_FB_USED{{{DCGM_SEL}}}", "사용 GPU {{gpu}}", "A"),
                target(f"DCGM_FI_DEV_FB_FREE{{{DCGM_SEL}}}", "여유 GPU {{gpu}}", "B"),
            ],
            unit="mbytes",
            x=0,
            y=24,
        ),
        timeseries(
            19,
            "VRAM 사용 비율",
            "FB_USED / (FB_USED + FB_FREE). GPU 메모리 사용이 줄어도 실제 청구 비용이 줄었다는 뜻은 아니다.",
            [
                target(
                    f"DCGM_FI_DEV_FB_USED{{{DCGM_SEL}}} / (DCGM_FI_DEV_FB_USED{{{DCGM_SEL}}} + DCGM_FI_DEV_FB_FREE{{{DCGM_SEL}}})",
                    legend,
                )
            ],
            unit="percentunit",
            x=12,
            y=24,
            minimum=0,
            maximum=1,
        ),
        text(
            20,
            "지원하지 않는 항목",
            "- **Tensor Core 사용률**(`DCGM_FI_PROF_PIPE_TENSOR_ACTIVE`)은 profiling 지표라 현재 exporter 목록에 없어 패널을 제거했다.\n"
            "- **XID 오류**(`DCGM_FI_DEV_XID_ERRORS`)도 현재 확인된 목록에 없다. 없는 값을 정상(0)으로 그리지 않는다.\n"
            "- 값이 비어 있거나 DCGM 의 비정상 sentinel(매우 큰 정수)로 오면 정상 관측값이 아니다. 패널에서 이상값은 별도로 확인한다.\n"
            "- exporter 설정은 이 대시보드를 채우려고 바꾸지 않는다. GPU 별 식별 라벨(gpu·UUID·modelName·Hostname)은 배포 후 실제 표본으로 확인한다.",
            x=0,
            y=32,
            h=6,
        ),
    ]
    shell["panels"] = retarget(panels)
    return shell


# ── CloudNativePG (Grafana 20417 revision 4) ─────────────────────────────────

CNPG_REMOVE_IDS = {
    676,  # Alerts(alertlist): Alertmanager 를 쓰지 않는다
    354,  # Backups 머리글
    360,  # Last Base Backup
    362,  # Last archived WAL
    364,  # First Recoverability Point
    588,  # 마지막 백업 경과(Health)
    612,  # WAL 아카이브 경과(Health)
    655,  # Operator reconcile 오류(Health)
    589,  # Operator Ready(Health)
}
CNPG_REMOVE_TITLES_IN_WAL = {
    "WAL Segment Archive Status",
    "Archiver Status [5m]",
    "Last Archive Age",
}
CNPG_REMOVE_ROWS = {239: "Backups", 794: "Extensions", 696: "Operator"}
CNPG_LAG_IDS = {465, 466, 467, 468, 16, 14, 59, 20}
CNPG_RENAMES = {
    338: (
        "선택한 인스턴스의 최근 서버 시작 시각",
        "cnpg_pg_postmaster_start_time 의 최댓값이다. **승격(failover) 증거가 아니다**: Replica 가 "
        "재시작해도 값이 바뀌고, 재시작 없이 승격되면 바뀌지 않는다. 승격은 Primary/Replica 역할 "
        "(cnpg_pg_replication_in_recovery)과 rw 대상 변경으로 확인한다.",
    )
}
CNPG_LAG_NOTE = (
    "\n\n※ 이 값은 복제 지연의 한 관측값이다. 쓰기가 없는 유휴 DB 에서는 '마지막 트랜잭션 재생 이후 경과 시간'처럼 "
    "커질 수 있어, 그것만으로 실제 복제가 밀렸다고 읽지 않는다. Replica 승격 여부는 역할 지표와 DB 상태 확인을 함께 본다."
)


def build_cnpg() -> Panel:
    upstream = load_upstream("cnpg-20417-r4")
    shell = copy.deepcopy(upstream)
    for key in ("__inputs", "__requires", "__elements", "gnetId", "revision"):
        shell.pop(key, None)
    shell.update(
        {
            "uid": DASHBOARD_UIDS["postgres-cnpg"],
            "title": "PostgreSQL·복제 (CloudNativePG)",
            "description": "CloudNativePG 대시보드 20417 revision 4 를 mafest-db(CNPG) 환경에 맞게 줄인 것이다. "
            "백업·Operator·Extensions 영역과 Alertmanager 패널은 현재 수집/구성되지 않아 제외했다. 출처는 dashboards/PROVENANCE.md.",
            "id": None,
            "version": 1,
            "refresh": "30s",
            "time": {"from": "now-30m", "to": "now"},
            "tags": TAGS + ["cloudnativepg", "postgres"],
            "timezone": "utc",
        }
    )
    shell["annotations"]["list"].append(
        {
            "datasource": {"type": "grafana", "uid": "-- Grafana --"},
            "enable": True,
            "iconColor": "orange",
            "name": "실험 구간·장애 주입·설정 변경",
            "target": {"limit": 100, "matchAny": False, "tags": ["experiment"], "type": "tags"},
        }
    )
    variables = []
    for variable in shell["templating"]["list"]:
        if variable["name"] in ("DS_PROMETHEUS", "operatorNamespace"):
            continue  # datasource 는 고정 uid 를 쓰고, Operator 지표는 수집하지 않는다
        if variable["name"] == "namespace":
            variable["current"] = {"selected": True, "text": "mafest-data", "value": "mafest-data"}
        if variable["name"] == "cluster":
            variable["current"] = {"selected": True, "text": "mafest-db", "value": "mafest-db"}
        variables.append(variable)
    shell["templating"]["list"] = variables

    kept: list[Panel] = []
    skip_until_next_row = False
    for panel in shell["panels"]:
        if panel["id"] in CNPG_REMOVE_IDS:
            continue
        if panel["type"] == "row" and panel["id"] in CNPG_REMOVE_ROWS:
            skip_until_next_row = True
            continue
        if panel["type"] == "row":
            skip_until_next_row = False
        if skip_until_next_row:
            continue
        if panel["type"] == "row" and panel.get("panels"):
            panel["panels"] = [
                p for p in panel["panels"] if p.get("title") not in CNPG_REMOVE_TITLES_IN_WAL
            ]
        kept.append(panel)
    shell["panels"] = kept
    _annotate_cnpg(shell["panels"])
    last_y = max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in kept)
    shell["panels"].append(
        text(
            900,
            "이 대시보드에서 제외한 영역",
            "- **Backups·WAL 아카이브**: 백업/아카이브가 구성되어 있다고 확인되지 않아 제외했다(빈 값을 정상으로 보이지 않기 위해).\n"
            "- **Operator**: CNPG operator 지표는 수집 대상이 아니다.\n"
            "- **Extensions**, **Alerts(alertlist)**: 추가 수집·Alertmanager 가 필요하다.\n"
            "- 추가 SQL 수집이나 별도 exporter 가 필요한 패널은 지원하지 않는다. DB 설정은 바꾸지 않는다.",
            x=0,
            y=last_y,
            h=5,
        )
    )
    retarget(shell)
    return shell


def _annotate_cnpg(panels: list[Panel]) -> None:
    for panel in panels:
        if panel["id"] in CNPG_RENAMES:
            panel["title"], panel["description"] = CNPG_RENAMES[panel["id"]]
        if panel["id"] in CNPG_LAG_IDS:
            panel["description"] = (panel.get("description") or "") + CNPG_LAG_NOTE
        for nested in panel.get("panels") or []:
            if nested["id"] in CNPG_LAG_IDS:
                nested["description"] = (nested.get("description") or "") + CNPG_LAG_NOTE


# ── mafest 서비스·복구 (자체 제작) ───────────────────────────────────────────

APP = 'job=~"$job"'
_LLM_TOTAL = f"sum by (feature) (rate(mafest_llm_calls_total{{{APP}}}[$__rate_interval]))"
_LLM_ERRORS = (
    f'sum by (feature) (rate(mafest_llm_calls_total{{{APP}, result!="ok"}}[$__rate_interval]))'
)
#: 오류 분자가 없는 feature 는 (0 * 전체 호출률)로 채운다 — 전체 호출 시계열이 있을 때만 생기므로
#: 무호출·미수집은 채우지 않고, 호출률 0 이면 0/0 이라 값이 없다.
LLM_ERROR_RATIO = f"({_LLM_ERRORS} or (0 * {_LLM_TOTAL})) / {_LLM_TOTAL}"
API_POD = 'namespace="mafest-app", pod=~"mafest-api-.*"'


def build_mafest() -> Panel:
    shell = dashboard_shell(
        DASHBOARD_UIDS["mafest-service"],
        "mafest 서비스·복구",
        "mafest API 앱 지표(/metrics, 닫힌 라벨)로 만든 최소 대시보드. 실험 E1~E7 의 검색·LLM·DB 복구를 본다. "
        "지표 대응과 한계는 dashboards/METRICS.md.",
        TAGS + ["mafest"],
    )
    shell["templating"] = {
        "list": [
            query_variable(
                "job",
                "수집 대상(job)",
                "label_values(mafest_http_requests_total, job)",
                include_all=True,
            )
        ]
    }
    shell["links"] = [
        {
            "asDropdown": True,
            "icon": "external link",
            "includeVars": False,
            "keepTime": True,
            "tags": ["persona-experiment"],
            "targetBlank": False,
            "title": "실험 대시보드",
            "type": "dashboards",
        },
        {
            "asDropdown": True,
            "icon": "external link",
            "includeVars": False,
            "keepTime": True,
            "tags": ["kubernetes-mixin"],
            "targetBlank": False,
            "title": "Kubernetes 자원",
            "type": "dashboards",
        },
    ]
    p: list[Panel] = []
    y = 0
    p.append(row(1, "1. 검색 상태", y))
    y += 1
    p.append(
        timeseries(
            2,
            "검색 요청률 (endpoint별)",
            "mafest_http_requests_total. search 와 search_stream 을 나눠 본다.",
            [
                target(
                    f'sum by (endpoint) (rate(mafest_http_requests_total{{{APP}, endpoint=~"search|search_stream"}}[$__rate_interval]))',
                    "{{endpoint}}",
                )
            ],
            unit="reqps",
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            3,
            "HTTP 상태 분류별 요청률",
            "status_class 별. 스트림은 시작 시점에 200 으로 정해져 이후 오류 이벤트가 나가도 2xx 로 센다. HTTP 200 은 정상 검색·정상 생성이 아니다.",
            [
                target(
                    f'sum by (endpoint, status_class) (rate(mafest_http_requests_total{{{APP}, endpoint=~"search|search_stream"}}[$__rate_interval]))',
                    "{{endpoint}} {{status_class}}",
                )
            ],
            unit="reqps",
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        timeseries(
            4,
            "HTTP 처리 시간 p50·p95",
            "mafest_http_request_duration_seconds. 검색은 응답 완료까지, **search_stream 은 스트림이 끝날 때까지**의 시간이다. 첫 표·첫 문장 표시 시간이 아니다.",
            quantiles(
                "mafest_http_request_duration_seconds",
                f'{APP}, endpoint=~"search|search_stream"',
                group="endpoint",
            ),
            unit="s",
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            5,
            "검색 대기열 (API 작업 스레드)",
            "mafest_search_queue_length. **API 검색 작업을 기다리는 수**이며 vLLM 엔진 대기열과 다르다.",
            [target(f"max by (pod) (mafest_search_queue_length{{{APP}}})", "{{pod}}")],
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        timeseries(
            6,
            "검색 대기 시간 p50·p95",
            "mafest_search_queue_wait_seconds. API 작업 스레드를 기다린 시간이다.",
            quantiles("mafest_search_queue_wait_seconds", APP),
            unit="s",
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            7,
            "시한 초과",
            "mafest_search_queue_timeouts_total 은 대기 중 취소와 비스트림의 실행 중 시한 초과를 함께 센다. 스트림의 시한 초과는 stage_failures(stage=answer)로만 보인다.",
            [
                target(
                    f"sum(increase(mafest_search_queue_timeouts_total{{{APP}}}[$__rate_interval]))",
                    "대기열·비스트림 시한 초과",
                    "A",
                ),
                target(
                    f"sum by (stage) (increase(mafest_answer_stage_failures_total{{{APP}}}[$__rate_interval]))",
                    "단계 실패 {{stage}}",
                    "B",
                ),
            ],
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        timeseries(
            8,
            "/answer 경로 결과 (outcome·generated_by)",
            "mafest_answer_outcome_total 은 **/answer 경로에서만** 기록된다. 공개 /v1/search 의 outcome·generated_by 지표는 현재 없다(미지원).",
            [
                target(
                    f"sum by (outcome, generated_by) (increase(mafest_answer_outcome_total{{{APP}}}[$__rate_interval]))",
                    "{{outcome}} / {{generated_by}}",
                )
            ],
            x=0,
            y=y,
            w=24,
        )
    )
    y += 8

    p.append(row(10, "2. LLM 결과와 검증", y))
    y += 1
    p.append(
        timeseries(
            11,
            "LLM 호출 결과 (feature·result별)",
            "mafest_llm_calls_total. result: ok, config, http, timeout, connection, bad_response, cancelled, deadline.",
            [
                target(
                    f"sum by (feature, result) (rate(mafest_llm_calls_total{{{APP}}}[$__rate_interval]))",
                    "{{feature}} {{result}}",
                )
            ],
            unit="reqps",
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            12,
            "LLM 호출 중 ok 가 아닌 비율",
            "ok 가 아닌 호출 / 전체 호출. 앱이 라벨 조합을 호출 시점에 만들어 첫 오류 전에는 오류 시계열이 없으므로, "
            "**전체 호출 시계열이 있는 feature 에 한해** 없는 오류 분자를 0 으로 보완한다. 호출이 없거나 "
            "수집이 안 되면(분모 없음·0) 값이 없다 — 0% 로 채우지 않는다.",
            [
                target(
                    LLM_ERROR_RATIO,
                    "{{feature}}",
                )
            ],
            unit="percentunit",
            x=12,
            y=y,
            minimum=0,
            maximum=1,
        )
    )
    y += 8
    p.append(
        timeseries(
            13,
            "fallback 건수",
            "mafest_llm_fallbacks_total. summary·suggest 만 기록한다(answer fallback 은 /answer 경로의 generated_by=fallback). 사용자 화면에서 fallback 안내를 숨긴 결정과 별개로 운영자는 여기서 본다.",
            [
                target(
                    f"sum by (feature) (increase(mafest_llm_fallbacks_total{{{APP}}}[$__rate_interval]))",
                    "{{feature}}",
                )
            ],
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            14,
            "검증에서 제외된 항목 수",
            "mafest_llm_rejected_items_total. 일부 항목을 제외하고도 정상 답변이 완성될 수 있다. **요청 실패율이나 틀린 답변 비율이 아니다.**",
            [
                target(
                    f"sum by (feature) (increase(mafest_llm_rejected_items_total{{{APP}}}[$__rate_interval]))",
                    "{{feature}}",
                )
            ],
            x=12,
            y=y,
        )
    )
    y += 8

    p.append(row(20, "3. DB 연결과 복구", y))
    y += 1
    p.append(
        timeseries(
            21,
            "풀 차용 대기 시간 p95",
            "mafest_db_pool_borrow_wait_seconds. pool: main(SQL), graph(AGE).",
            quantiles("mafest_db_pool_borrow_wait_seconds", APP, group="pool", quants=(0.95,)),
            unit="s",
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            22,
            "풀 차용 시한 초과",
            "mafest_db_pool_borrow_timeouts_total.",
            [
                target(
                    f"sum by (pool) (increase(mafest_db_pool_borrow_timeouts_total{{{APP}}}[$__rate_interval]))",
                    "{{pool}}",
                )
            ],
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        timeseries(
            23,
            "연결 폐기 사유",
            "mafest_db_pool_discards_total. reason: connection_lost, session_init, base_exception.",
            [
                target(
                    f"sum by (pool, reason) (increase(mafest_db_pool_discards_total{{{APP}}}[$__rate_interval]))",
                    "{{pool}} {{reason}}",
                )
            ],
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            24,
            "재시도 attempt·success·failure",
            "mafest_db_retries_total. 연결 끊김일 때만 시한 안에서 1회 재시도한다. skipped_no_deadline 은 남은 시한이 없어 재시도하지 않은 경우다.",
            [
                target(
                    f"sum by (result) (increase(mafest_db_retries_total{{{APP}}}[$__rate_interval]))",
                    "{{result}}",
                )
            ],
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        timeseries(
            25,
            "상품군 러너 실패",
            "mafest_domain_runner_failures_total. kind: storage(연결·자원·시한), code(SQL·열·데이터 오류). 상품군 이름 라벨은 없다.",
            [
                target(
                    f"sum by (kind) (increase(mafest_domain_runner_failures_total{{{APP}}}[$__rate_interval]))",
                    "{{kind}}",
                )
            ],
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            26,
            "저장소 가용 마지막 관측값",
            "mafest_dependency_up 은 요청 처리 결과로 갱신되는 **마지막 관측값**이다. 능동 health check 가 아니므로 요청이 없으면 갱신되지 않는다.",
            [target(f"mafest_dependency_up{{{APP}}}", "{{target}} {{pod}}")],
            x=12,
            y=y,
            minimum=0,
            maximum=1,
        )
    )
    y += 8
    p.append(
        timeseries(
            27,
            "readiness 판정 결과",
            "mafest_readiness_checks_total. result: ready, config, pool, timeout, db, graph, shutting_down.",
            [
                target(
                    f"sum by (result) (increase(mafest_readiness_checks_total{{{APP}}}[$__rate_interval]))",
                    "{{result}}",
                )
            ],
            x=0,
            y=y,
            w=24,
        )
    )
    y += 8

    p.append(row(30, "4. 상태 연결", y))
    y += 1
    p.append(
        timeseries(
            31,
            "API Pod Ready",
            "kube_pod_status_ready(condition=true). 1 이면 Ready.",
            [target(f'kube_pod_status_ready{{{API_POD}, condition="true"}}', "{{pod}}")],
            x=0,
            y=y,
            minimum=0,
            maximum=1,
        )
    )
    p.append(
        timeseries(
            32,
            "API 컨테이너 재시작",
            "kube_pod_container_status_restarts_total 의 구간 증가량. Pod 교체·counter reset 으로 값이 달라질 수 있다.",
            [
                target(
                    f"increase(kube_pod_container_status_restarts_total{{{API_POD}}}[$__rate_interval])",
                    "{{pod}}",
                )
            ],
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        timeseries(
            33,
            "API CPU",
            "container_cpu_usage_seconds_total 증가율(코어). mafest 앱은 process_* 지표를 노출하지 않아 cAdvisor 값을 쓴다.",
            [
                target(
                    f'sum by (pod) (rate(container_cpu_usage_seconds_total{{{API_POD}, container="api"}}[$__rate_interval]))',
                    "{{pod}}",
                )
            ],
            unit="short",
            x=0,
            y=y,
        )
    )
    p.append(
        timeseries(
            34,
            "API 메모리",
            "container_memory_working_set_bytes.",
            [
                target(
                    f'container_memory_working_set_bytes{{{API_POD}, container="api"}}', "{{pod}}"
                )
            ],
            unit="bytes",
            x=12,
            y=y,
        )
    )
    y += 8
    p.append(
        text(
            35,
            "실험 중 annotation 사용",
            "실험 시작·종료, 장애 주입, 설정 변경 시각에는 Grafana annotation 을 **태그 `experiment`**로 남긴다(패널에서 Ctrl+클릭). 이 대시보드의 annotation 에 표시된다. 상단 링크로 vLLM·GPU·CNPG·Kubernetes 대시보드로 이동한다. Prometheus 수집 간격(30초)보다 짧은 사건은 대시보드만으로 정확히 잴 수 없으므로 클라이언트 시각·프로세스 기록을 함께 남긴다.",
            x=0,
            y=y,
            h=5,
        )
    )
    shell["panels"] = retarget(p)
    return shell


# ── 출력과 점검 ──────────────────────────────────────────────────────────────


def provenance() -> dict[str, Any]:
    originals = {}
    for name in sorted(UPSTREAM_FILES):
        raw = read_upstream(name)
        originals[name] = {
            "url": UPSTREAM_SOURCES[name][0],
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "derived": UPSTREAM_FILES[name],
        }
    return {"originals": originals, "derived_uids": DASHBOARD_UIDS}


def outputs() -> dict[str, str]:
    built = {
        "vllm-serving": build_vllm(),
        "gpu-dcgm": build_dcgm(),
        "postgres-cnpg": build_cnpg(),
        "mafest-service": build_mafest(),
    }
    files = {f"{name}.json": dumps(document) for name, document in built.items()}
    files["provenance.json"] = dumps(provenance())
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="커밋된 파일이 재생성 결과와 같은지만 확인"
    )
    args = parser.parse_args(argv)
    stale = []
    for name, content in outputs().items():
        path = DASHBOARDS / name
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(name)
        else:
            path.write_text(content, encoding="utf-8")
    if stale:
        print("재생성 결과와 다르다: " + ", ".join(stale), file=sys.stderr)
        return 1
    print("대시보드 정본이 재생성 결과와 같다" if args.check else "대시보드 정본을 만들었다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
