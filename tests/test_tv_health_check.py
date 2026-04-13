"""Tests for tv_health_check module."""

import socket
import time
import unittest
from unittest.mock import MagicMock, patch

from tv_health_check import (
    CheckResult,
    HealthReport,
    HealthStatus,
    TVHealthChecker,
    run_health_check,
)


class TestHealthStatus(unittest.TestCase):
    def test_enum_values(self):
        self.assertEqual(HealthStatus.OK.value, "ok")
        self.assertEqual(HealthStatus.DEGRADED.value, "degraded")
        self.assertEqual(HealthStatus.DOWN.value, "down")
        self.assertEqual(HealthStatus.UNKNOWN.value, "unknown")


class TestCheckResult(unittest.TestCase):
    def test_is_healthy_ok(self):
        result = CheckResult(name="test", status=HealthStatus.OK)
        self.assertTrue(result.is_healthy())

    def test_is_healthy_degraded(self):
        result = CheckResult(name="test", status=HealthStatus.DEGRADED)
        self.assertFalse(result.is_healthy())

    def test_is_healthy_down(self):
        result = CheckResult(name="test", status=HealthStatus.DOWN)
        self.assertFalse(result.is_healthy())


class TestHealthReport(unittest.TestCase):
    def test_empty_report_is_unknown(self):
        report = HealthReport()
        self.assertEqual(report.overall_status, HealthStatus.UNKNOWN)
        self.assertFalse(report.is_healthy())

    def test_all_ok(self):
        report = HealthReport(
            checks=[
                CheckResult(name="a", status=HealthStatus.OK),
                CheckResult(name="b", status=HealthStatus.OK),
            ]
        )
        self.assertEqual(report.overall_status, HealthStatus.OK)
        self.assertTrue(report.is_healthy())

    def test_one_down_makes_report_down(self):
        report = HealthReport(
            checks=[
                CheckResult(name="a", status=HealthStatus.OK),
                CheckResult(name="b", status=HealthStatus.DOWN),
            ]
        )
        self.assertEqual(report.overall_status, HealthStatus.DOWN)
        self.assertFalse(report.is_healthy())

    def test_down_takes_priority_over_degraded(self):
        report = HealthReport(
            checks=[
                CheckResult(name="a", status=HealthStatus.DEGRADED),
                CheckResult(name="b", status=HealthStatus.DOWN),
            ]
        )
        self.assertEqual(report.overall_status, HealthStatus.DOWN)

    def test_degraded_without_down(self):
        report = HealthReport(
            checks=[
                CheckResult(name="a", status=HealthStatus.OK),
                CheckResult(name="b", status=HealthStatus.DEGRADED),
            ]
        )
        self.assertEqual(report.overall_status, HealthStatus.DEGRADED)

    def test_summary_structure(self):
        report = HealthReport(
            checks=[
                CheckResult(
                    name="dns",
                    status=HealthStatus.OK,
                    message="resolved",
                    latency_ms=10.5,
                )
            ],
            timestamp=1234567890.0,
        )
        summary = report.summary()
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["timestamp"], 1234567890.0)
        self.assertEqual(len(summary["checks"]), 1)
        check = summary["checks"][0]
        self.assertEqual(check["name"], "dns")
        self.assertEqual(check["status"], "ok")
        self.assertEqual(check["message"], "resolved")
        self.assertEqual(check["latency_ms"], 10.5)


class TestTVHealthCheckerDNS(unittest.TestCase):
    def setUp(self):
        self.checker = TVHealthChecker(host="data.tradingview.com", timeout=5.0)

    @patch("tv_health_check.socket.getaddrinfo")
    def test_dns_ok(self, mock_getaddrinfo):
        mock_getaddrinfo.return_value = [("AF_INET", None, None, None, ("1.2.3.4", 0))]
        result = self.checker.check_dns()
        self.assertEqual(result.name, "dns")
        self.assertEqual(result.status, HealthStatus.OK)
        self.assertIn("data.tradingview.com", result.message)
        self.assertIsNotNone(result.latency_ms)

    @patch("tv_health_check.socket.getaddrinfo")
    def test_dns_failure(self, mock_getaddrinfo):
        mock_getaddrinfo.side_effect = socket.gaierror("Name or service not known")
        result = self.checker.check_dns()
        self.assertEqual(result.status, HealthStatus.DOWN)
        self.assertIn("DNS resolution failed", result.message)


class TestTVHealthCheckerConnectivity(unittest.TestCase):
    def setUp(self):
        self.checker = TVHealthChecker(
            host="data.tradingview.com",
            port=443,
            timeout=5.0,
            latency_warn_ms=500.0,
        )

    @patch("tv_health_check.socket.create_connection")
    def test_connectivity_ok(self, mock_create_conn):
        mock_sock = MagicMock()
        mock_create_conn.return_value.__enter__ = MagicMock(return_value=mock_sock)
        mock_create_conn.return_value.__exit__ = MagicMock(return_value=False)
        result = self.checker.check_connectivity()
        self.assertEqual(result.name, "connectivity")
        self.assertEqual(result.status, HealthStatus.OK)
        self.assertIsNotNone(result.latency_ms)

    @patch("tv_health_check.socket.create_connection")
    def test_connectivity_timeout(self, mock_create_conn):
        mock_create_conn.side_effect = socket.timeout("timed out")
        result = self.checker.check_connectivity()
        self.assertEqual(result.status, HealthStatus.DOWN)
        self.assertIn("timed out", result.message)

    @patch("tv_health_check.socket.create_connection")
    def test_connectivity_os_error(self, mock_create_conn):
        mock_create_conn.side_effect = OSError("Connection refused")
        result = self.checker.check_connectivity()
        self.assertEqual(result.status, HealthStatus.DOWN)
        self.assertIn("Connection failed", result.message)

    @patch("tv_health_check.time.monotonic")
    @patch("tv_health_check.socket.create_connection")
    def test_high_latency_is_degraded(self, mock_create_conn, mock_monotonic):
        mock_sock = MagicMock()
        mock_create_conn.return_value.__enter__ = MagicMock(return_value=mock_sock)
        mock_create_conn.return_value.__exit__ = MagicMock(return_value=False)
        # Simulate 600ms latency
        mock_monotonic.side_effect = [0.0, 0.6]
        result = self.checker.check_connectivity()
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertIn("High latency", result.message)
        self.assertAlmostEqual(result.latency_ms, 600.0, places=0)


class TestTVHealthCheckerRun(unittest.TestCase):
    @patch.object(TVHealthChecker, "check_connectivity")
    @patch.object(TVHealthChecker, "check_dns")
    def test_run_returns_report_with_all_checks(
        self, mock_dns, mock_connectivity
    ):
        mock_dns.return_value = CheckResult(name="dns", status=HealthStatus.OK)
        mock_connectivity.return_value = CheckResult(
            name="connectivity", status=HealthStatus.OK
        )
        checker = TVHealthChecker()
        report = checker.run()
        self.assertIsInstance(report, HealthReport)
        self.assertEqual(len(report.checks), 2)
        self.assertEqual(report.overall_status, HealthStatus.OK)


class TestRunHealthCheckConvenienceFn(unittest.TestCase):
    @patch.object(TVHealthChecker, "run")
    def test_delegates_to_checker(self, mock_run):
        mock_run.return_value = HealthReport(
            checks=[CheckResult(name="dns", status=HealthStatus.OK)]
        )
        report = run_health_check(host="example.com", port=443, timeout=3.0)
        mock_run.assert_called_once()
        self.assertIsInstance(report, HealthReport)


if __name__ == "__main__":
    unittest.main()
