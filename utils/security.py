"""Security utilities: SSRF protection, secret redaction, prompt injection defense, RBAC."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Iterable
from urllib.parse import urlparse

from app.constants import DISALLOWED_SHOPIFY_PATHS

# Hostnames explicitly blocked for SSRF protection
BLOCKED_HOSTNAMES: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
        "100.100.100.200",
    }
)

# Regex patterns for secret redaction in logs and Discord messages
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"([MN][A-Za-z\d]{23,}\.[\w-]{6}\.[\w-]{27,})"), "[REDACTED_DISCORD_TOKEN]"),
    (re.compile(r"(Bearer\s+[A-Za-z0-9\-._~+/]+=*)", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"([?&](?:key|api_key|token|access_token)=)[^&\s]+", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(r"(\"private_key\"\s*:\s*\")[^\"]+(\")", re.IGNORECASE),
        r"\1[REDACTED_PRIVATE_KEY]\2",
    ),
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:above|previous)", re.IGNORECASE),
    re.compile(r"system\s*prompt\s*:", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:a|an)\s+", re.IGNORECASE),
)


class SSRFError(ValueError):
    """Raised when a URL fails SSRF or domain allowlist validation."""


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Redact API keys, tokens, auth headers, and private keys from text."""
    result = text
    for secret in extra_secrets:
        if secret and len(secret) >= 8:
            result = result.replace(secret, "[REDACTED]")
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def is_ip_public(ip_str: str) -> bool:
    """Return True only if IP is globally routable (not private, loopback, link-local, reserved)."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def validate_url_static(
    url: str,
    *,
    allowed_domains: Iterable[str] | None = None,
    block_shopify_sensitive_paths: bool = True,
) -> str:
    """Perform static SSRF & allowlist checks on a URL without DNS resolution."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise SSRFError("Only http:// and https:// URLs are allowed.")
    if parsed.username or parsed.password:
        raise SSRFError("URLs containing embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise SSRFError("URL must contain a valid hostname.")
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise SSRFError(f"Blocked internal/metadata hostname: {hostname}")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not is_ip_public(hostname):
            raise SSRFError(f"Non-public IP address is not allowed: {hostname}")

    if allowed_domains is not None:
        normalized_allowed = {d.lower().removeprefix("www.") for d in allowed_domains if d}
        host_norm = hostname.removeprefix("www.")
        if normalized_allowed and host_norm not in normalized_allowed:
            raise SSRFError(f"Domain '{hostname}' is not in the configured allowlist.")

    if block_shopify_sensitive_paths:
        path_lower = (parsed.path or "/").lower()
        for prefix in DISALLOWED_SHOPIFY_PATHS:
            if path_lower == prefix or path_lower.startswith(prefix + "/"):
                raise SSRFError(f"Sensitive Shopify path is disallowed: {prefix}")

    return url.strip()


async def validate_url_safe(
    url: str,
    *,
    allowed_domains: Iterable[str] | None = None,
    block_shopify_sensitive_paths: bool = True,
    resolve_dns: bool = True,
) -> tuple[str, list[str]]:
    """Validate URL statically and resolve DNS to ensure all target IPs are public.

    Returns (validated_url, resolved_public_ips).
    """
    validated = validate_url_static(
        url,
        allowed_domains=allowed_domains,
        block_shopify_sensitive_paths=block_shopify_sensitive_paths,
    )
    parsed = urlparse(validated)
    hostname = (parsed.hostname or "").lower()
    if not resolve_dns:
        return validated, []

    loop = asyncio.get_running_loop()
    try:
        addr_info = await loop.getaddrinfo(
            hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise SSRFError(f"DNS resolution failed for '{hostname}': {exc}") from exc

    resolved_ips: list[str] = []
    for entry in addr_info:
        ip_str = str(entry[4][0])
        if not is_ip_public(ip_str):
            raise SSRFError(
                f"Hostname '{hostname}' resolved to non-public IP '{ip_str}'."
            )
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise SSRFError(f"No valid public IP addresses resolved for '{hostname}'.")

    return validated, resolved_ips


def neutralize_prompt_injection(text: str) -> str:
    """Neutralize obvious prompt-injection directives found inside untrusted webpage text."""
    cleaned = text or ""
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("[FILTERED_DIRECTIVE]", cleaned)
    return cleaned


def is_guild_allowed(guild_id: int | None, configured_guild_id: int | None) -> bool:
    """Validate that an interaction comes from the allowlisted Discord guild."""
    if configured_guild_id is None:
        return True
    return guild_id == configured_guild_id


def is_admin_member(
    role_ids: Iterable[int],
    has_manage_guild: bool,
    admin_role_id: int | None,
) -> bool:
    """Check whether a Discord member has admin privileges for /settings and /sync."""
    if admin_role_id is not None and admin_role_id in set(role_ids):
        return True
    return has_manage_guild
