"""Strict free-only provider routing for Consistency Frame.

FREE_ONLY excludes paid APIs, credits, subscriptions, expiring promotional
allowances, and unknown-cost routes. Only explicitly evidenced local tools
with local-only data handling and no provider credential may be selected.
"""
from __future__ import annotations

FREE_ONLY = "FREE_ONLY"
SUPPORTED_POLICIES = (FREE_ONLY,)


def validate_provider_policy(policy: str) -> list[str]:
    if policy not in SUPPORTED_POLICIES:
        return [f"provider_policy {policy!r} is unsupported; FREE_ONLY is mandatory"]
    return []


def is_free_local_provider(provider: dict) -> bool:
    if not isinstance(provider, dict):
        return False
    privacy = provider.get("privacy_transmission")
    return (
        provider.get("cost_model") == "local-free"
        and provider.get("authorization_required") is False
        and isinstance(privacy, str)
        and privacy.strip().startswith("local-only")
    )


__all__ = ["FREE_ONLY", "SUPPORTED_POLICIES",
           "validate_provider_policy", "is_free_local_provider"]
