"""Read app.log and answer three questions about the errors."""
from collections import Counter

errors_by_service = Counter()
errors_by_minute = Counter()
times = {}  # service -> list of response times in ms

with open("app.log") as f:
    for line in f:
        # Example: 2026-01-15 09:20:11 ERROR payments ms=4100 database timeout
        parts = line.split()
        time, level, service = parts[1], parts[2], parts[3]
        ms = int(parts[4].replace("ms=", ""))

        times.setdefault(service, []).append(ms)
        if level == "ERROR":
            errors_by_service[service] += 1
            errors_by_minute[time[:5]] += 1

print("Errors by service:")
for service, total in errors_by_service.most_common():
    print(f"  {service}: {total}")

print("Average response time:")
for service, values in times.items():
    print(f"  {service}: {sum(values) / len(values):.0f} ms")

print("Minutes with more errors:")
for minute, total in errors_by_minute.most_common(3):
    print(f"  {minute}: {total}")
