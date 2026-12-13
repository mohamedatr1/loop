"""Loop Python SDK — provider-neutral agent execution recording."""
from .client import LoopClient, ToolBlocked, GuardedTools, run_guarded, LoopDeliveryError
from .providers import FakeProvider, OpenAICompatibleProvider, AnthropicProvider

__all__ = ["LoopClient", "ToolBlocked", "GuardedTools", "run_guarded", "LoopDeliveryError", "FakeProvider", "OpenAICompatibleProvider", "AnthropicProvider"]
__version__ = "1.6.0"
