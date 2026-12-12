"""Loop Python SDK — provider-neutral agent execution recording."""
from .client import LoopClient, ToolBlocked, GuardedTools, run_guarded, LoopDeliveryError
from .providers import FakeProvider, OpenAICompatibleProvider

__all__ = ["LoopClient", "ToolBlocked", "GuardedTools", "run_guarded", "LoopDeliveryError", "FakeProvider", "OpenAICompatibleProvider"]
__version__ = "1.0.0"
