# Production Support Labs

Small labs I use to practice technically for support and operations interviews. Each one gives you a problem that looks like a real ticket, and you have to find the cause with logs, commands and a clear method.

I built them with the help of an AI assistant (Claude). Everything here is simulated: the companies, tickets, logs and data are not real and do not come from any employer.

## Labs

| Lab | What you practice | Tools |
|---|---|---|
| [Web cache incidents](web-cache-incidents) | Stale content, blocked queue, 404, 500 and slow page in a site with a cache layer | Python, curl, HTTP headers, logs |
| [Log analysis](log-analysis) | Count errors, find the slowest service and the time of the peak | Python, grep, awk |
| [Payment flow](payment-flow) | Follow a payment by status and decide what to check when it is stuck | ISO 20022 messages |

## How I work on each problem

1. **Impact:** who is affected, and since when?
2. **Evidence:** reproduce the problem and read the logs layer by layer.
3. **Mitigation:** bring the service back first.
4. **Root cause:** find why it happened and fix it or escalate it with evidence.
5. **Closure:** verify the fix and write a short note with the next step.

## Requirements

Python 3.8 or newer. There is nothing else to install.
