from collections import Counter
from math import inf
from threading import Lock


class Telemetry:
    bounds = (0.01, 0.05, 0.1, 0.3, 0.7, 1, 2, 5, 10, 30, inf)

    def __init__(self):
        self.lock = Lock()
        self.calls = Counter()
        self.duration = Counter()
        self.bucket = Counter()

    def record(self, route, status, elapsed):
        with self.lock:
            self.calls[(route, status)] += 1
            self.duration[route] += elapsed
            for boundary in self.bounds:
                if elapsed <= boundary:
                    self.bucket[(route, boundary)] += 1

    def export(self):
        with self.lock:
            lines = [
                "# TYPE mechanic_http_requests_total counter",
                "# TYPE mechanic_http_duration_seconds histogram",
            ]
            for (route, status), count in sorted(self.calls.items()):
                lines.append(f'mechanic_http_requests_total{{route="{route}",status="{status}"}} {count}')
            for route, total in sorted(self.duration.items()):
                for boundary in self.bounds:
                    ceiling = "+Inf" if boundary == inf else str(boundary)
                    count = self.bucket[route, boundary]
                    lines.append(f'mechanic_http_duration_seconds_bucket{{route="{route}",le="{ceiling}"}} {count}')
                lines.append(f'mechanic_http_duration_seconds_sum{{route="{route}"}} {total}')
                lines.append(f'mechanic_http_duration_seconds_count{{route="{route}"}} {self.bucket[route, inf]}')
            return "\n".join(lines) + "\n"
