"""
TV (TradingView) Health Check Module

Monitors the health of TradingView connections, data feeds, and related services.
"""

import time
import socket
import logging
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum

logger = logging.getLogger(__name__)


class HealthStatus(Enum):
    OK = "ok"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"


@dataclass
class CheckResult:
    name: str
    status: HealthStatus
    message: str = ""
    latency_ms: Optional[float] = None

    def is_healthy(self) -> bool:
        return self.status == HealthStatus.OK


@dataclass
class HealthReport:
    checks: list[CheckResult] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    @property
    def overall_status(self) -> HealthStatus:
        if not self.checks:
            return HealthStatus.UNKNOWN
        statuses = {c.status for c in self.checks}
        if HealthStatus.DOWN in statuses:
            return HealthStatus.DOWN
        if HealthStatus.DEGRADED in statuses:
            return HealthStatus.DEGRADED
        if all(c.status == HealthStatus.OK for c in self.checks):
            return HealthStatus.OK
        return HealthStatus.UNKNOWN

    def is_healthy(self) -> bool:
        return self.overall_status == HealthStatus.OK

    def summary(self) -> dict:
        return {
            "status": self.overall_status.value,
            "timestamp": self.timestamp,
            "checks": [
                {
                    "name": c.name,
                    "status": c.status.value,
                    "message": c.message,
                    "latency_ms": c.latency_ms,
                }
                for c in self.checks
            ],
        }


class TVHealthChecker:
    """
    Performs health checks for TradingView connectivity and services.

    Args:
        host: TradingView host to check (default: data.tradingview.com)
        port: Port to check connectivity on (default: 443)
        timeout: Socket connection timeout in seconds (default: 5)
        latency_warn_ms: Latency threshold (ms) above which status becomes DEGRADED
    """

    TV_HOST = "data.tradingview.com"
    TV_PORT = 443

    def __init__(
        self,
        host: str = TV_HOST,
        port: int = TV_PORT,
        timeout: float = 5.0,
        latency_warn_ms: float = 500.0,
    ):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.latency_warn_ms = latency_warn_ms

    def check_connectivity(self) -> CheckResult:
        """Check TCP connectivity to the TradingView host."""
        start = time.monotonic()
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout):
                latency_ms = (time.monotonic() - start) * 1000
            if latency_ms > self.latency_warn_ms:
                return CheckResult(
                    name="connectivity",
                    status=HealthStatus.DEGRADED,
                    message=f"High latency: {latency_ms:.1f}ms (warn threshold: {self.latency_warn_ms}ms)",
                    latency_ms=latency_ms,
                )
            return CheckResult(
                name="connectivity",
                status=HealthStatus.OK,
                message=f"Connected to {self.host}:{self.port}",
                latency_ms=latency_ms,
            )
        except socket.timeout:
            latency_ms = (time.monotonic() - start) * 1000
            return CheckResult(
                name="connectivity",
                status=HealthStatus.DOWN,
                message=f"Connection timed out after {self.timeout}s",
                latency_ms=latency_ms,
            )
        except OSError as exc:
            latency_ms = (time.monotonic() - start) * 1000
            return CheckResult(
                name="connectivity",
                status=HealthStatus.DOWN,
                message=f"Connection failed: {exc}",
                latency_ms=latency_ms,
            )

    def check_dns(self) -> CheckResult:
        """Check DNS resolution for the TradingView host."""
        start = time.monotonic()
        try:
            socket.getaddrinfo(self.host, None)
            latency_ms = (time.monotonic() - start) * 1000
            return CheckResult(
                name="dns",
                status=HealthStatus.OK,
                message=f"DNS resolved {self.host}",
                latency_ms=latency_ms,
            )
        except socket.gaierror as exc:
            latency_ms = (time.monotonic() - start) * 1000
            return CheckResult(
                name="dns",
                status=HealthStatus.DOWN,
                message=f"DNS resolution failed for {self.host}: {exc}",
                latency_ms=latency_ms,
            )

    def run(self) -> HealthReport:
        """Run all health checks and return a HealthReport."""
        report = HealthReport()
        for check_fn in (self.check_dns, self.check_connectivity):
            result = check_fn()
            logger.info(
                "check=%s status=%s latency_ms=%s message=%s",
                result.name,
                result.status.value,
                f"{result.latency_ms:.1f}" if result.latency_ms is not None else "n/a",
                result.message,
            )
            report.checks.append(result)
        return report


def run_health_check(
    host: str = TVHealthChecker.TV_HOST,
    port: int = TVHealthChecker.TV_PORT,
    timeout: float = 5.0,
    latency_warn_ms: float = 500.0,
) -> HealthReport:
    """Convenience function to run a full TV health check."""
    checker = TVHealthChecker(
        host=host,
        port=port,
        timeout=timeout,
        latency_warn_ms=latency_warn_ms,
    )
    return checker.run()


if __name__ == "__main__":
    import json

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    report = run_health_check()
    print(json.dumps(report.summary(), indent=2))
