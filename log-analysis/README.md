# Log analysis

**Ticket (simulated):** users say that payments failed for some minutes this morning. You only have `app.log`.

Each line has the date, time, level, service, response time and message:

```
2026-01-15 09:20:11 ERROR payments ms=4100 database timeout
```

## Questions

1. Which service has more errors?
2. When did the problem start and end?
3. What is the most likely cause, and what would you check next?

## With Python

```bash
cd log-analysis
python analyze_log.py
```

The script reads the log line by line, splits each line by spaces and counts the errors with `Counter`. This is the output:

```
Errors by service:
  payments: 15
  reports: 4
  orders: 4
  auth: 4
Average response time:
  reports: 391 ms
  payments: 791 ms
  orders: 307 ms
  auth: 328 ms
Minutes with more errors:
  09:21: 5
  09:26: 4
  09:25: 3
```

## With Linux commands

```bash
# Errors by service
grep ERROR app.log | awk '{print $4}' | sort | uniq -c | sort -rn

# First and last database timeout
grep "database timeout" app.log | sed -n '1p;$p'
```

<details><summary>Answer</summary>

- **Service:** payments has most of the errors.
- **Time:** the database timeouts go from 09:21 to 09:26.
- **Likely cause:** 14 of the 15 payment errors are `database timeout`, so I would check blocking sessions, slow queries and the number of connections in the database at that time. The log alone does not prove the root cause.
- **Other errors:** the few `connection refused` lines are spread over time and services, so they look like a different problem.
</details>
