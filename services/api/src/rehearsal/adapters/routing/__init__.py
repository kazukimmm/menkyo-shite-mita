"""経路計算の実装（偽物：FakeRoutingEngine、本物：OtpRoutingEngine）。"""

from rehearsal.adapters.routing.fake import FakeRoutingEngine
from rehearsal.adapters.routing.otp import OTP_VERSION, OtpRoutingEngine
from rehearsal.adapters.routing.scenarios import RoutingScenario, ScenarioPoint

__all__ = [
    "OTP_VERSION",
    "FakeRoutingEngine",
    "OtpRoutingEngine",
    "RoutingScenario",
    "ScenarioPoint",
]
