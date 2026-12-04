"""Fetch Gateway (S02): the only way Meridian talks to the open web."""

from meridian.tools.fetch_gateway.config import FetchConfig, load_fetch_config
from meridian.tools.fetch_gateway.errors import (
    FetchBlocked,
    FetchError,
    FetchHttpError,
    FetchTransportError,
)
from meridian.tools.fetch_gateway.gateway import FetchGateway, FetchResult, GatewayStats
from meridian.tools.fetch_gateway.offline import OfflineTransport
from meridian.tools.fetch_gateway.pacer import Pacer
from meridian.tools.fetch_gateway.resolver import Resolver, StaticResolver, SystemResolver
from meridian.tools.fetch_gateway.robots import RobotsRules, parse_robots

__all__ = [
    "FetchBlocked",
    "FetchConfig",
    "FetchError",
    "FetchGateway",
    "FetchHttpError",
    "FetchResult",
    "FetchTransportError",
    "GatewayStats",
    "OfflineTransport",
    "Pacer",
    "Resolver",
    "RobotsRules",
    "StaticResolver",
    "SystemResolver",
    "load_fetch_config",
    "parse_robots",
]
