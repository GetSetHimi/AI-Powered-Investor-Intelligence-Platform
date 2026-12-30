# Phase 7 — product, deployment, and portfolio handoff

## Problems addressed

The README described an older Azure-first prototype and did not lead with what the current code actually implements or what is measured. The Kubernetes API deployment used an unpinned `latest` image, had no probes/resource bounds/security context, and its service created a public load balancer by default.

## Design decisions and trade-offs

- Rewrote the README around local setup, implemented capability, current API surfaces, measured retrieval results, and known verification gaps. Removed the previous product/channel branding from the UI and retained author attribution in the README.
- Kubernetes manifests now use a commit-SHA image placeholder, a private `ClusterIP` service, non-root/read-only execution, health probes, resource requests/limits, rolling update settings, and a CPU HPA. Operators must substitute the exact tested image SHA before applying.
- Existing dashboard and API behavior remain the product surface. A separate polished comparison/review/agent timeline/evaluation UI was not built here; implementing it without browser workflow validation would overstate completion.
- No deployment was performed. The manual Azure workflow only builds and pushes a commit-tagged image after CI.

## Files created or changed

- `README.md`: current engineering overview, local setup, APIs, evaluation reference, attribution and licensing note.
- `k8s/deployment.yaml`, `k8s/service.yaml`, `k8s/hpa.yaml`: bounded and hardened API deployment baseline.
- `docs/IMPLEMENTATION_PLAN.md`, `docs/PHASE_7.md`: status, decisions, and remaining portfolio/release work.

## Verification record

- README and manifest content were reviewed against the implementation and existing CI workflow.
- Kubernetes manifests were YAML-parsed during the final static configuration pass.
- Docker and Kubernetes were not available, so no image build, Compose startup, manifest admission, or browser E2E run was claimed.
- Repository-wide Ruff, mypy, pytest, and `git diff --check` results are reported in [Phase 6](PHASE_6.md).

## Remaining risks and acceptance

- Phase 7 is partial: no company comparison dashboard, report review/publish UI, agent execution timeline, evaluation UI, accessibility audit, or browser E2E workflow was added.
- HPA requires a metrics-server and cluster capacity; resource values are initial configuration, not measured sizing.
- The image tag placeholder must be replaced with a tested SHA. Secret values and ingress/TLS policy must be configured in the target environment.
- No LICENSE file was found in the initial audit. Redistribution rights for original source and assets remain unresolved.
- AKS and any cloud resource deployment remain untested and were not performed.

Phase 7 documentation and deployment baseline are complete locally. Product UI and live release validation remain open; no production-readiness claim is made.
