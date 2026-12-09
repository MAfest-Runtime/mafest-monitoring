"""대시보드 빌더와 검사기가 함께 쓰는 상수와 작은 도우미.

Grafana datasource 는 monitoring-stack 이 만드는 기본 Prometheus(uid `prometheus`)로 고정한다.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DASHBOARDS = ROOT / "dashboards"
# 원본 대시보드를 받아 두는 곳. 라이선스를 확인하지 않은 원본을 공개 레포로 재배포하지 않으려고
# Git에 넣지 않는다(.gitignore). 없으면 read_upstream()이 받아서 해시를 확인한 뒤 저장한다.
UPSTREAM = DASHBOARDS / "upstream"

DS: dict[str, str] = {"type": "prometheus", "uid": "prometheus"}
DS_EXPR: dict[str, str] = {"type": "__expr__", "uid": "__expr__"}

#: 운영 대시보드 파일 이름(확장자 제외)과 고정 UID.
#: 플랫폼의 monitoring-stack Argo Application이 이 레포를 직접 읽어 배포한다(docs/adr/0001).
DASHBOARD_UIDS: dict[str, str] = {
    "vllm-serving": "persona-vllm",
    "gpu-dcgm": "persona-gpu",
    "postgres-cnpg": "persona-cnpg",
    "mafest-service": "persona-mafest",
}

#: 측정 대시보드. 측정 환경은 Argo 밖에서 회차마다 올리고 지우므로,
#: 플랫폼의 측정 환경 overlay에 사본으로 둔다. 빌더가 만들지 않고 이 JSON을 직접 고친다.
BENCH_DASHBOARD_UIDS: dict[str, str] = {
    "bench-vllm": "persona-bench-vllm",
}

ALL_DASHBOARD_UIDS: dict[str, str] = {**DASHBOARD_UIDS, **BENCH_DASHBOARD_UIDS}

#: 고정해서 검토한 원본과 파생 대시보드. 내려받은 파일은 `dashboards/upstream/` 아래에 둔다.
UPSTREAM_FILES: dict[str, str] = {
    "vllm-23991-r3": "vllm-serving",
    "dcgm-12239-r2": "gpu-dcgm",
    "cnpg-20417-r4": "postgres-cnpg",
}

#: 원본의 고정 revision 주소와 sha256. 검토한 바이트와 다르면 빌드를 멈춘다.
#: grafana.com에서 같은 revision이 바뀌어도 조용히 섞이지 않게 하려는 것이다.
UPSTREAM_SOURCES: dict[str, tuple[str, str]] = {
    "vllm-23991-r3": (
        "https://grafana.com/api/dashboards/23991/revisions/3/download",
        "3f617bcc09d5f0eaf1fb12e333f13c6a75d1ae37440116016db4d8b64376d870",
    ),
    "dcgm-12239-r2": (
        "https://grafana.com/api/dashboards/12239/revisions/2/download",
        "7964f18e887229776641132095f41df561b8e29323e6be3d4d2f7c681f2e4dfe",
    ),
    "cnpg-20417-r4": (
        "https://grafana.com/api/dashboards/20417/revisions/4/download",
        "f9820909e9eea45d537ef22f2703953082d267ac1d0f530f212d44d729600faa",
    ),
}
DOWNLOAD_TIMEOUT_SECONDS = 60


def dumps(document: Any) -> str:
    """정본 JSON 직렬화. 결정적이어야 `--check` 가 재생성 결과와 비교할 수 있다."""
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def load(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def read_upstream(name: str) -> bytes:
    """고정한 원본의 바이트를 돌려준다. 받아 둔 파일이 없으면 받아서 저장한다.

    받아 둔 파일이든 새로 받은 것이든 sha256이 UPSTREAM_SOURCES와 다르면 ValueError를 낸다.
    다른 바이트로 정본을 만들면 변환 규칙이 그대로여도 결과가 조용히 바뀌기 때문이다.
    네트워크 오류는 그대로 올린다.
    """
    url, expected = UPSTREAM_SOURCES[name]
    path = UPSTREAM / f"{name}.json"
    if path.exists():
        raw = path.read_bytes()
    else:
        request = urllib.request.Request(
            url, headers={"User-Agent": "mafest-monitoring-dashboard-builder"}
        )
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            raw = response.read()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise ValueError(f"원본 {name}의 sha256이 검토한 값과 다르다: {actual}")
    if not path.exists():
        UPSTREAM.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return raw


def load_upstream(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(read_upstream(name).decode("utf-8"))
    return loaded
