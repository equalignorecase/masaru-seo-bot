"""Input and URL normalization / validation helpers."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

TRACKING_QUERY_PARAMS: frozenset[str] = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "srsltid",
    }
)

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize_url(url: str, *, strip_tracking_params: bool = True) -> str:
    """Normalize a URL for consistent deduplication and comparison."""
    raw = url.strip()
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme!r}")
    if not parsed.netloc:
        raise ValueError("URL must include a hostname.")

    hostname = (parsed.hostname or "").lower()
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{hostname}:{port}" if port else hostname

    path = parsed.path or "/"
    path = re.sub(r"/{2,}", "/", path)
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    query_pairs = parse_qsl(parsed.query, keep_blank_values=False)
    if strip_tracking_params:
        query_pairs = [
            (k, v) for k, v in query_pairs if k.lower() not in TRACKING_QUERY_PARAMS
        ]
    query_pairs.sort()
    query = urlencode(query_pairs)

    return urlunparse((scheme, netloc, path, "", query, ""))


def extract_domain(url: str) -> str:
    """Extract normalized lowercase hostname from a URL or bare domain."""
    raw = url.strip()
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if not parsed.hostname:
        raise ValueError(f"Cannot extract domain from: {url!r}")
    return parsed.hostname.lower()


def resolve_relative_url(base_url: str, href: str) -> str | None:
    """Resolve a link href against base_url, ignoring mailto/tel/javascript/anchors."""
    href_clean = href.strip()
    if not href_clean or href_clean.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    joined = urljoin(base_url, href_clean)
    parsed = urlparse(joined)
    if parsed.scheme not in ("http", "https"):
        return None
    return joined


def sanitize_untrusted_text(text: str, max_length: int = 2000) -> str:
    """Strip control chars and truncate untrusted webpage text before sending to AI."""
    cleaned = _CONTROL_CHARS_RE.sub("", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_length:
        return cleaned[: max_length - 3] + "..."
    return cleaned


def classify_shopify_page_type(url: str) -> str:
    """Infer Shopify page type from URL path heuristics."""
    path = (urlparse(url).path or "/").lower().rstrip("/") or "/"
    if path == "/":
        return "homepage"
    if "/products/" in path:
        return "product"
    if "/collections/" in path:
        return "collection"
    if "/blogs/" in path:
        return "blog"
    if "/pages/" in path:
        return "page"
    return "other"


def is_same_domain(url: str, allowed_domain: str) -> bool:
    """Return True if URL hostname matches allowed_domain (exact or www. equivalent)."""
    try:
        host = extract_domain(url)
        target = extract_domain(allowed_domain)
    except ValueError:
        return False
    return host == target or host.removeprefix("www.") == target.removeprefix("www.")
