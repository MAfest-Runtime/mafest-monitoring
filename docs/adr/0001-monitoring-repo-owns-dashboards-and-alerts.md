---
status: accepted
---

# 대시보드와 알림 규칙의 정본을 mafest-monitoring에 두고 Argo가 main을 직접 읽는다

대시보드 정본은 persona-ops-lab에, 알림 규칙 정본은 mafest-platform에 흩어져 있었다. 플랫폼은 대시보드 사본과 해시를 따로 커밋해야 했다. 이제 두 정본을 공개 레포 mafest-monitoring에 모은다. 플랫폼의 monitoring-stack Argo Application은 이 레포의 main 브랜치를 source로 직접 읽는다(2026-12-09 사용자 결정).

수집 선언과 monitoring-stack·DCGM Helm values는 플랫폼에 남는다. 수집 대상의 label과 포트는 워크로드와 함께 바뀌기 때문이다.

## Considered Options

- **플랫폼이 사본과 해시를 커밋한다(기존 방식).** 승인 SHA 하나로 모든 것을 고정할 수 있지만, 대시보드를 바꿀 때마다 두 레포에 PR이 필요했다.
- **플랫폼이 mafest-monitoring commit SHA를 고정한다.** 승인 지점은 하나로 유지된다. 하지만 사본 갱신 PR이 SHA 갱신 PR로 바뀔 뿐이라 채택하지 않았다.
- **수집 선언과 Helm values까지 옮긴다.** 워크로드 label이나 포트가 바뀔 때 두 레포를 함께 고쳐야 해서 채택하지 않았다.

## Consequences

- **main에 들어온 변경이 다음 수동 Sync 때 운영 Grafana와 Prometheus에 들어간다.** 플랫폼의 승인 SHA 점검은 이 레포의 대시보드와 알림 규칙을 막지 못한다. 그래서 이 레포의 PR 검사(JSON 형식, 대시보드 UID, promtool 규칙 테스트)가 유일한 관문이다.
- **잘못된 알림 규칙이 merge되면 Prometheus가 규칙 로딩에 실패할 수 있다.** main에 merge하기 전에 promtool 검사가 반드시 통과해야 한다.
- **측정 대시보드는 예외다.** 측정 환경은 Argo 밖에서 회차마다 사람이 올리고 지운다. 그래서 측정 대시보드는 플랫폼의 측정 환경 overlay에 사본과 해시로 둔다.
- **persona-ops-lab의 대시보드와 규칙은 옮긴 뒤 지운다.** 새 위치를 안내하는 문서만 남긴다. 실험 절차와 부하 도구는 ops-lab에 그대로 둔다.
- **공개 레포다.** 대시보드와 규칙에 비밀값, 사용자 원문, 내부 주소를 넣지 않는다.
