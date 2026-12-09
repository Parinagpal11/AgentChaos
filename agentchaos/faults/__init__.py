"""Injectable faults: latency, rate_limit, timeout, malformed, stale_data, injection."""

from agentchaos.faults.base import BaseFault, Fault, ShortCircuit, ToolCall, ToolResult, error_result
from agentchaos.faults.injection import Injection
from agentchaos.faults.latency import Latency
from agentchaos.faults.malformed import Malformed
from agentchaos.faults.rate_limit import RateLimit
from agentchaos.faults.stale_data import StaleData
from agentchaos.faults.timeout import Timeout

__all__ = [
    "BaseFault",
    "Fault",
    "Injection",
    "Latency",
    "Malformed",
    "RateLimit",
    "ShortCircuit",
    "StaleData",
    "Timeout",
    "ToolCall",
    "ToolResult",
    "error_result",
]
