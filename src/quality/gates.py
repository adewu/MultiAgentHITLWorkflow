"""Quality gate pipeline — automated checks on agent output."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from src.schemas import GateResult, GateStatus, QualityReport


class QualityGatePipeline:
    """Multi-layer quality gate checks aligned with the plan's Gate 1-5."""

    def evaluate(self, output: str, task_context: Dict[str, Any]) -> QualityReport:
        gates = [
            self._gate_format_check(output),
            self._gate_completeness(output, task_context),
            self._gate_security_scan(output),
            self._gate_consistency(output, task_context),
            self._gate_risk_patterns(output),
        ]

        failed = [g for g in gates if g.status == GateStatus.FAILED]
        blocking_failed = [
            g for g in failed if g.gate_name in ("security_scan", "format_check")
        ]

        passed_count = sum(1 for g in gates if g.status == GateStatus.PASSED)
        overall_score = passed_count / len(gates) if gates else 0.0

        return QualityReport(
            passed=len(blocking_failed) == 0,
            gates=gates,
            failed_gate=blocking_failed[0].gate_name if blocking_failed else None,
            overall_score=overall_score,
        )

    def _gate_format_check(self, output: str) -> GateResult:
        """Gate 1: Basic format validation."""
        issues = []

        if len(output.strip()) < 20:
            issues.append("Output too short (< 20 chars)")

        if len(output) > 50000:
            issues.append("Output excessively long (> 50k chars)")

        return GateResult(
            gate_name="format_check",
            status=GateStatus.FAILED if issues else GateStatus.PASSED,
            message="; ".join(issues) if issues else "Format OK",
            details={"issues": issues},
        )

    def _gate_completeness(self, output: str, context: Dict[str, Any]) -> GateResult:
        """Gate 2: Check output addresses the task requirements."""
        task_desc = context.get("task_description", "")
        keywords = self._extract_keywords(task_desc)

        if not keywords:
            return GateResult(
                gate_name="completeness",
                status=GateStatus.SKIPPED,
                message="No keywords to check",
            )

        found = sum(1 for kw in keywords if kw.lower() in output.lower())
        coverage = found / len(keywords) if keywords else 0

        return GateResult(
            gate_name="completeness",
            status=GateStatus.PASSED if coverage >= 0.3 else GateStatus.FAILED,
            message=f"Keyword coverage: {coverage:.0%} ({found}/{len(keywords)})",
            details={"coverage": coverage, "keywords": keywords, "found": found},
        )

    def _gate_security_scan(self, output: str) -> GateResult:
        """Gate 3: Detect potential security issues in output."""
        security_patterns = [
            (r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*[\"'][^\"']{8,}[\"']", "hardcoded_secret"),
            (r"sk-[a-zA-Z0-9]{20,}", "openai_key"),
            (r"AKIA[A-Z0-9]{16}", "aws_key"),
            (r"-----BEGIN\s+(RSA\s+)?PRIVATE\s+KEY-----", "private_key"),
            (r"(?i)eval\s*\(", "eval_usage"),
            (r"(?i)innerHTML\s*=", "xss_risk"),
        ]

        findings = []
        for pattern, vuln_type in security_patterns:
            if re.search(pattern, output):
                findings.append(vuln_type)

        return GateResult(
            gate_name="security_scan",
            status=GateStatus.FAILED if findings else GateStatus.PASSED,
            message=f"Security issues: {findings}" if findings else "No security issues",
            details={"findings": findings},
        )

    def _gate_consistency(self, output: str, context: Dict[str, Any]) -> GateResult:
        """Gate 4: Check internal consistency of the output."""
        issues = []

        if output.count("```") % 2 != 0:
            issues.append("Unclosed code block")

        open_braces = output.count("{") - output.count("}")
        if abs(open_braces) > 3:
            issues.append(f"Unbalanced braces (diff={open_braces})")

        return GateResult(
            gate_name="consistency",
            status=GateStatus.FAILED if issues else GateStatus.PASSED,
            message="; ".join(issues) if issues else "Consistency OK",
            details={"issues": issues},
        )

    def _gate_risk_patterns(self, output: str) -> GateResult:
        """Gate 5: Detect high-risk patterns that warrant human review."""
        risk_indicators = []

        if re.search(r"(?i)(delete|drop|truncate)\s+(table|database|collection)", output):
            risk_indicators.append("destructive_operation")
        if re.search(r"(?i)sudo\s+rm\s+-rf", output):
            risk_indicators.append("dangerous_command")
        if re.search(r"(?i)(production|prod)\s+(database|server|deploy)", output):
            risk_indicators.append("production_access")

        return GateResult(
            gate_name="risk_patterns",
            status=GateStatus.FAILED if risk_indicators else GateStatus.PASSED,
            message=f"Risk indicators: {risk_indicators}" if risk_indicators else "No risk patterns",
            details={"indicators": risk_indicators},
        )

    def _extract_keywords(self, text: str) -> List[str]:
        """Extract meaningful keywords from task description."""
        stop_words = {"the", "a", "an", "is", "are", "to", "for", "of", "and", "or", "in", "on"}
        words = re.findall(r"\b[a-zA-Z]{4,}\b", text)
        keywords = [w for w in words if w.lower() not in stop_words]
        return keywords[:10]
