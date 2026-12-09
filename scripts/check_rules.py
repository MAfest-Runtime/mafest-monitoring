"""알림 규칙(PrometheusRule)을 promtool 로 검사한다. 클러스터를 호출하지 않는다.

    python scripts/check_rules.py

1) check rules: 문법과 PromQL
2) test rules: rules/tests/alert-rules.test.yaml 의 합성 시계열로 발화·미발화

promtool 이 있으면 그것을, 없으면 docker 의 prom/prometheus 이미지를 쓴다.
둘 다 없으면 검사하지 못한 것이므로 실패로 끝낸다(통과로 보고하지 않는다).
시험은 규칙의 expr 만 본다. annotations 문구에 시험이 묶이지 않도록
시험용 복사본에서는 annotations 를 뺀다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
RULE_FILE = ROOT / "rules" / "alerting" / "prometheus-rule.yaml"
TEST_FILE = ROOT / "rules" / "tests" / "alert-rules.test.yaml"
PROMETHEUS_IMAGE = "prom/prometheus:v3.5.0"


def rule_groups(path: Path) -> list[dict[str, Any]]:
    """PrometheusRule 리소스에서 promtool 이 읽는 groups 만 꺼낸다."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if document.get("kind") != "PrometheusRule":
        raise ValueError(f"{path.name}: PrometheusRule 이 아니다")
    if document.get("metadata", {}).get("labels", {}).get("release") != "monitoring-stack":
        raise ValueError(f"{path.name}: release=monitoring-stack label 이 없다(Prometheus 미로딩)")
    groups: list[dict[str, Any]] = document["spec"]["groups"]
    return groups


def without_annotations(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stripped = []
    for group in groups:
        rules = [{key: value for key, value in rule.items() if key != "annotations"}
                 for rule in group["rules"]]  # fmt: skip
        stripped.append({**group, "rules": rules})
    return stripped


def promtool(work_dir: Path, *args: str) -> list[str]:
    if shutil.which("promtool"):
        return ["promtool", *args]
    if shutil.which("docker"):
        # 임시 폴더는 만든 사용자만 읽을 수 있다(0700). 이미지 기본 사용자(nobody)로 돌면
        # Linux에서는 읽지 못하므로 현재 사용자로 실행한다.
        # macOS의 docker는 파일 권한을 다르게 다뤄 이 차이가 드러나지 않는다.
        user = f"{os.getuid()}:{os.getgid()}"
        return ["docker", "run", "--rm", "--user", user, "-v", f"{work_dir}:/w", "-w", "/w",
                "--entrypoint", "promtool", PROMETHEUS_IMAGE, *args]  # fmt: skip
    raise RuntimeError("promtool도 docker도 없어 규칙을 검사하지 못했다")


def main() -> int:
    groups = rule_groups(RULE_FILE)
    with tempfile.TemporaryDirectory() as directory:
        work_dir = Path(directory)
        (work_dir / "full.yaml").write_text(yaml.safe_dump({"groups": groups}, allow_unicode=True))
        (work_dir / "rules.yaml").write_text(
            yaml.safe_dump({"groups": without_annotations(groups)}, allow_unicode=True)
        )
        shutil.copy(TEST_FILE, work_dir / "alert-rules.test.yaml")
        for args in (("check", "rules", "full.yaml"), ("test", "rules", "alert-rules.test.yaml")):
            subprocess.run(promtool(work_dir, *args), cwd=work_dir, check=True)
    print("알림 규칙 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
