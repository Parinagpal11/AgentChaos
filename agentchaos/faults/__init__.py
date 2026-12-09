"""Injectable faults. Sprint 1: latency, rate_limit."""

from agentchaos.faults.base import BaseFault, Fault, ShortCircuit, ToolCall, ToolResult, error_result
from agentchaos.faults.latency import Latency
from agentchaos.faults.rate_limit import RateLimit

__all__ = [
    "BaseFault",
    "Fault",
    "Latency",
    "RateLimit",
    "ShortCircuit",
    "ToolCall",
    "ToolResult",
    "error_result",
]
