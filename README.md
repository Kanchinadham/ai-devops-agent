# AI DevOps Agent

A read-only operational diagnostic agent for the Live System Monitor and Incident Tracker API portfolio services. The dashboard triggers a real health scan of both services in parallel and presents observed HTTP status, latency, anomaly classification, and troubleshooting recommendations.

## Intelligence and autonomy

The agent uses an adaptive statistical baseline (median and median absolute deviation over up to 20 recent healthy latency samples) and deterministic diagnostic rules. It is not an LLM or a production autonomous remediation system. When observations are sparse it uses an explicit initial threshold. Slow and unsuccessful requests are not treated as confirmed outages because free hosting may have a cold start.

- Observe: fixed allowlist of two public HTTPS health endpoints, no redirects or user-supplied targets.
- Analyze: compare latency against learned baseline, classify healthy / slow / unconfirmed.
- Recommend: actionable troubleshooting steps; no remote writes, cloud credentials, restarts, or notifications.
- Remember: bounded in-memory history; scans on demand only, at most one per minute and one in progress. State and baselines reset when the host restarts.

## Run

```sh
python3 -m unittest -v
python3 agent.py
# http://localhost:8080
```

```sh
docker build -t ai-devops-agent .
docker run --rm -p 127.0.0.1:8080:8080 ai-devops-agent
```

HTTP endpoints: GET / (dashboard), GET /health, GET /api/state, POST /api/scan (requires X-Portfolio-Scan: 1, no body). Public demo checks only the two linked portfolio systems. No sensitive information is entered or stored. Free plan usage and cold starts can affect readings.

## Deployment

Docker image uses a non-root user. GitHub Actions runs unit tests and builds the container. Configure Render as a Docker Web Service with PORT=8080, /health as health check and auto-deploy after CI checks pass.
