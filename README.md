# AI DevOps Agent v2

[Live dashboard](https://ai-devops-agent-zzl3.onrender.com) · [CI](https://github.com/Kanchinadham/ai-devops-agent/actions/workflows/ci.yml)

Read-only DevOps portfolio agent for two public health endpoints: Live System Monitor and Incident Tracker API. The agent records real HTTP status and latency, learns robust latency baselines, and produces actionable incident runbooks.

## Capabilities

- Scheduled background monitoring when enabled on an always-on host, plus manual scanning. Scheduled scans wait for an active scan to finish and take priority over additional manual scans.
- Automatic cold-start recovery checks: a temporary HTTP 502/503/504 or network failure is retried up to four times with 5, 10, 20 and 25-second delays. A 75-second retry budget and 15-second per-request socket timeout bound ordinary retry behavior; network/DNS behavior may extend actual time. Other HTTP errors and unexpected health responses are not retried.
- The dashboard shows in-progress retry status, each attempt's HTTP code, total check duration, final response latency, and confirmed recovery both within a scan and between scans. A recovery is confirmed only by a valid HTTP 200 health response; it does not prove the cause of the original error.
- Detect anomalies and track consecutive observations; repeated anomalies trigger investigation. A healthy retry recovery resets the anomaly streak, does not trigger AI by itself, and does not train the latency baseline.
- Automated read-only troubleshooting runbooks; no remote restarts, rollbacks, credentials for infrastructure or command execution.
- Optional OpenAI Responses API incident analysis (GPT-4.1 mini by default), only after at least two consecutive anomalous scheduled observations for the same service. Only bounded public health metadata is provided to the model. No logs or secrets are sent.
- Rate-limited AI: at most four attempts per rolling day and one per hour per running process. Manual public scans cannot call the API, alter scheduled anomaly counts, or train the scheduled baseline. A restart resets history and limits. The latest generated analysis is timestamped and retained as historical context until a new one is available. Set an independent provider budget and monitor usage.
- Rule-based fallback if AI is disabled or unavailable. Generated analysis is advisory, not proof of root cause.

## Run

```sh
python3 -m unittest -v
python3 agent.py
```

```sh
docker build -t ai-devops-agent .
docker run --rm -p 127.0.0.1:8080:8080 ai-devops-agent
```

## Deployment

Use a Docker Web Service on Render, PORT=8080, health path /health, and auto-deploy after CI passes.

| Environment variable | Value |
| --- | --- |
| MONITOR_INTERVAL_SECONDS | 300 for every five minutes on an always-on host; 0 disables scheduled checks |
| OPENAI_API_KEY | Secret, entered only in the hosting environment; never commit it |
| OPENAI_MODEL | gpt-4.1-mini (default) |

Cold-start retries run only during a requested scan or an already enabled scheduled check; no always-on keepalive requests, cloud operations or additional AI calls are introduced. Retries improve diagnostic resilience but do not prevent hosting idle shutdown. Continuous monitoring requires paid always-on compute; free hosting can sleep, and restarting or redeploying resets in-memory observations. API billing is separate. The dashboard reports actual configuration and analysis status. Configuring a key does not guarantee successful provider responses.

HTTP routes: GET /, GET /health, GET /api/state, POST /api/scan (requires X-Portfolio-Scan: 1 and empty body). Fixed HTTPS destinations; no user-supplied target URLs or cloud write access. Public data only. The manual scan header is not authentication; deploy behind a rate-limiting reverse proxy for stronger public-traffic protection. The built-in server caps active connections and sets an idle socket timeout.

## Tests

GitHub Actions runs Python unit tests, builds the non-root Docker container and verifies HTTP health/state endpoints. Tests also cover malformed health and AI responses, scheduled/manual scan isolation, cooldown and failure behavior, and real local HTTP requests, bounded retry timing, non-retryable failures, and recovery detection. The OpenAI response behavior is tested with a mock; actual AI calls require a configured key.
