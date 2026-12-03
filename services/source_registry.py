"""Per-college source registries and an allowlisted, SSRF-resistant fetcher.

This module integrates with ``CollegeBatch`` through its public ``manifest`` and
``directory`` properties only. It never changes batch/college state and never
imports the application or database layer. Source classifications are recorded
as claims; registration and retrieval do not approve a source as official.
"""

from __future__ import annotations

import email.utils
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import tempfile
import threading
import time
import urllib.parse
import urllib.robotparser
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from services.college_batch_state import InvalidTransition, require_campus_identity_review


REGISTRY_SCHEMA = "college_source_registry_v1"
QUARANTINE_SCHEMA = "source_conflict_quarantine_v1"
SOURCE_STATUSES = frozenset({"active", "quarantined"})
SOURCE_TYPES = frozenset({
    "website", "pdf", "official_website_claim", "official_pdf_claim", "government_disclosure", "institutional_report",
    "regulatory_document", "secondary_lead", "other",
})
DOMAIN_RELATIONSHIP_CLAIMS = frozenset({
    "unreviewed", "institution_controlled_claim", "authoritative_external_claim", "secondary_source_claim",
})
RETRIEVAL_STATUSES = frozenset({
    "not_retrieved", "succeeded", "failed", "blocked_policy", "blocked_robots", "unsupported_content",
})
_SOURCE_ID_PATTERN = re.compile(r"^src_[a-f0-9]{24}$")
_SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")


class SourceRegistryError(RuntimeError):
    """Base source registry error."""


class SourceRecordError(SourceRegistryError):
    """Malformed or inconsistent source record."""


class SourcePolicyError(SourceRegistryError):
    """URL or destination rejected by fetch policy."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.retryable = False
        self.status_code = None
        self.attempts = 0
        self.redirects = ()
        self.final_url = None


class FetchError(SourceRegistryError):
    """Retrieval failure with a stable code and retry metadata."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None,
                 retryable: bool = False, attempts: int = 0,
                 redirects: tuple[str, ...] = (), final_url: str | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable
        self.attempts = attempts
        self.redirects = redirects
        self.final_url = final_url


class CacheIntegrityError(SourceRegistryError):
    """Cached bytes do not match their content-addressed filename or registry hash."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _metadata(source: dict[str, Any]) -> dict[str, Any]:
    registered = source.get("registered_metadata")
    if isinstance(registered, dict):
        return json.loads(json.dumps(registered))
    return {key: source.get(key) for key in (
        "source_type_claim", "domain_relationship_claim", "publication_date",
        "last_modified_date", "document_version", "classification_evidence",
    )}


def _metadata_identity(value: dict[str, Any]) -> tuple[str, str]:
    digest = hashlib.sha256(_canonical_bytes(value)).hexdigest()
    return f"meta_{digest[:24]}", digest


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key!r}.")
        result[key] = value
    return result


def _normalize_host(host: str) -> str:
    if not host:
        raise SourcePolicyError("invalid_url", "URL must contain a hostname.")
    try:
        return host.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise SourcePolicyError("invalid_host", "URL hostname is not valid IDNA.") from exc


def _canonical_source_url(url: str) -> tuple[str, str]:
    if not isinstance(url, str) or not url.strip():
        raise SourceRecordError("source_url must be a non-empty URL.")
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        port = parsed.port
    except ValueError as exc:
        raise SourceRecordError(f"Invalid source URL: {exc}") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"https", "http"} or not parsed.hostname:
        raise SourceRecordError("Source URL must use HTTP or HTTPS and include a hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise SourceRecordError("Credentials are not allowed in source URLs.")
    host = _normalize_host(parsed.hostname)
    default_port = 443 if scheme == "https" else 80
    netloc_host = f"[{host}]" if ":" in host else host
    netloc = netloc_host if port in (None, default_port) else f"{netloc_host}:{port}"
    path = parsed.path or "/"
    canonical = urllib.parse.urlunsplit((scheme, netloc, path, parsed.query, ""))
    return canonical, host


def _domain_allowed(host: str, allowlist: frozenset[str]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in allowlist)


def _is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def _resolve_public(host: str, port: int) -> list[str]:
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise FetchError("dns_failed", f"Could not resolve {host}: {exc}", retryable=True) from exc
    addresses = list(dict.fromkeys(item[4][0] for item in results))
    if not addresses:
        raise FetchError("dns_empty", f"DNS returned no addresses for {host}.")
    return addresses


@dataclass(frozen=True)
class FetchPolicy:
    allowed_domains: frozenset[str]
    allow_http: bool = False
    allowed_ports: frozenset[int] = frozenset({80, 443})
    timeout_seconds: float = 12.0
    max_response_bytes: int = 12 * 1024 * 1024
    max_redirects: int = 5
    max_retries: int = 2
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 8.0
    min_interval_per_domain: float = 0.5
    respect_robots_txt: bool = True
    user_agent: str = "SmartCampusResearchBot/1.0 (+read-only public-source research)"
    allowed_content_types: frozenset[str] = frozenset({"text/html", "application/xhtml+xml", "application/pdf"})

    def __post_init__(self):
        normalized = frozenset(_normalize_host(item) for item in self.allowed_domains)
        if not normalized:
            raise ValueError("An explicit, non-empty domain allowlist is required.")
        object.__setattr__(self, "allowed_domains", normalized)
        if not self.allowed_ports or any(isinstance(port, bool) or not 1 <= port <= 65535 for port in self.allowed_ports):
            raise ValueError("allowed_ports must contain valid TCP port numbers.")
        if self.timeout_seconds <= 0 or self.max_response_bytes < 1:
            raise ValueError("Timeout and response-size limits must be positive.")
        if self.max_redirects < 0 or self.max_retries < 0:
            raise ValueError("Redirect and retry limits cannot be negative.")
        if self.min_interval_per_domain < 0 or self.backoff_base_seconds < 0 or self.backoff_max_seconds < 0:
            raise ValueError("Rate-limit and backoff durations cannot be negative.")
        if not self.user_agent.strip():
            raise ValueError("A descriptive User-Agent is required.")
        allowed_types = frozenset(item.split(";", 1)[0].strip().lower() for item in self.allowed_content_types)
        if not allowed_types or not allowed_types.issubset({"text/html", "application/xhtml+xml", "application/pdf"}):
            raise ValueError("Only HTML and PDF content types may be enabled.")
        object.__setattr__(self, "allowed_content_types", allowed_types)


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True)
class FetchResult:
    batch_id: str
    directory_id: int
    campus_id: int | None
    source_id: str
    source_url: str
    final_url: str
    content_type: str
    content_sha256: str
    cache_path: str
    status_code: int
    attempts: int
    redirects: tuple[str, ...] = ()
    cached: bool = False


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, address: str, port: int, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self._pinned_address = address

    def connect(self):
        self.sock = socket.create_connection((self._pinned_address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, address: str, port: int, timeout: float, context: ssl.SSLContext):
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._pinned_address = address

    def connect(self):
        raw = socket.create_connection((self._pinned_address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


class _PinnedHttpTransport:
    """Private one-hop transport; callers must enter through ``SafeFetcher``."""

    def __init__(self):
        self._ssl_context = ssl.create_default_context()

    def _request(self, url: str, address: str, timeout: float, max_bytes: int, user_agent: str) -> HttpResponse:
        parsed = urllib.parse.urlsplit(url)
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        port = parsed.port or (443 if scheme == "https" else 80)
        connection_cls = _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
        if scheme == "https":
            connection = connection_cls(host, address, port, timeout, self._ssl_context)
        else:
            connection = connection_cls(host, address, port, timeout)
        path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        host_header = f"[{host}]" if ":" in host else host
        if port not in (80, 443):
            host_header = f"{host_header}:{port}"
        try:
            connection.request("GET", path, headers={
                "Host": host_header,
                "User-Agent": user_agent,
                "Accept": "text/html, application/xhtml+xml, application/pdf;q=0.9, */*;q=0.1",
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            response = connection.getresponse()
            headers = {key.lower(): value for key, value in response.getheaders()}
            length = headers.get("content-length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise FetchError("response_too_large", f"Response Content-Length exceeds {max_bytes} bytes.")
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError("response_too_large", f"Response body exceeds {max_bytes} bytes.")
            return HttpResponse(response.status, headers, body)
        finally:
            connection.close()


class SafeFetcher:
    """Allowlisted, bounded HTML/PDF fetcher with robots and redirect checks."""

    _RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

    def __init__(
        self,
        policy: FetchPolicy,
        *,
        cache_subdirectory: str = "source_cache",
        resolver: Callable[[str, int], list[str]] = _resolve_public,
        transport: Any = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ):
        self.policy = policy
        cache_path = Path(cache_subdirectory)
        if cache_path.is_absolute() or cache_path.drive or ".." in cache_path.parts or not cache_path.parts:
            raise ValueError("cache_subdirectory must be a safe relative path within the batch.")
        self.cache_subdirectory = cache_path
        self.resolver = resolver
        self.transport = transport or _PinnedHttpTransport()
        self.clock = clock
        self.sleeper = sleeper
        self._rate_lock = threading.Lock()
        self._domain_next_time: dict[str, float] = {}
        self._domain_min_interval: dict[str, float] = {}
        self._robots_lock = threading.Lock()
        self._robots_cache: dict[str, urllib.robotparser.RobotFileParser | bool] = {}

    def _validated_url(self, url: str) -> tuple[str, str, int, list[str]]:
        try:
            parsed = urllib.parse.urlsplit(url)
            port = parsed.port
        except (TypeError, ValueError) as exc:
            raise SourcePolicyError("invalid_url", f"Invalid URL: {exc}") from exc
        scheme = parsed.scheme.lower()
        if scheme not in {"https", "http"} or (scheme == "http" and not self.policy.allow_http):
            raise SourcePolicyError("scheme_not_allowed", "HTTPS is required by the current fetch policy.")
        if not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise SourcePolicyError("invalid_url", "URL must have a hostname and contain no credentials.")
        host = _normalize_host(parsed.hostname)
        actual_port = port or (443 if scheme == "https" else 80)
        if actual_port not in self.policy.allowed_ports:
            raise SourcePolicyError("port_not_allowed", f"Destination port {actual_port} is not allowed.")
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise SourcePolicyError("non_public_host", f"Local/reserved hostname {host} is forbidden.")
        if not _domain_allowed(host, self.policy.allowed_domains):
            raise SourcePolicyError("domain_not_allowed", f"Domain {host} is not on the explicit allowlist.")
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            addresses = self.resolver(host, actual_port)
        else:
            if not _is_public_address(str(literal)):
                raise SourcePolicyError("non_public_address", f"IP destination {host} is not public.")
            addresses = [str(literal)]
        if not addresses or any(not _is_public_address(address) for address in addresses):
            raise SourcePolicyError(
                "non_public_address", f"{host} resolves to an empty set or a private, reserved, or non-public IP."
            )
        normalized_netloc_host = f"[{host}]" if ":" in host else host
        default_port = 443 if scheme == "https" else 80
        netloc = normalized_netloc_host if actual_port == default_port else f"{normalized_netloc_host}:{actual_port}"
        normalized = urllib.parse.urlunsplit((scheme, netloc, parsed.path or "/", parsed.query, ""))
        return normalized, host, actual_port, list(dict.fromkeys(addresses))

    def _wait_for_domain(self, host: str) -> None:
        with self._rate_lock:
            now = self.clock()
            next_time = self._domain_next_time.get(host, now)
            delay = max(0.0, next_time - now)
            interval = max(self.policy.min_interval_per_domain, self._domain_min_interval.get(host, 0.0))
            self._domain_next_time[host] = max(now, next_time) + interval
        if delay:
            self.sleeper(delay)

    def _retry_delay(self, response: HttpResponse | None, retry_index: int) -> float:
        retry_after = response.headers.get("retry-after") if response else None
        if retry_after:
            try:
                return min(self.policy.backoff_max_seconds, max(0.0, float(retry_after)))
            except ValueError:
                try:
                    date = email.utils.parsedate_to_datetime(retry_after)
                    if date.tzinfo is None:
                        date = date.replace(tzinfo=timezone.utc)
                    return min(self.policy.backoff_max_seconds, max(0.0, (date - datetime.now(timezone.utc)).total_seconds()))
                except (TypeError, ValueError, OverflowError):
                    pass
        return min(self.policy.backoff_max_seconds, self.policy.backoff_base_seconds * (2 ** retry_index))

    def _robots_allowed(self, url: str) -> bool:
        parsed = urllib.parse.urlsplit(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        with self._robots_lock:
            cached = self._robots_cache.get(origin)
        if cached is None:
            robots_url = urllib.parse.urljoin(origin, "/robots.txt")
            try:
                response, _, _, _ = self._request_redirects(
                    robots_url, bypass_robots=True, allowed_status={404, 410, 401, 403},
                )
                if response.status_code in {404, 410}:
                    rules: urllib.robotparser.RobotFileParser | bool = True
                elif response.status_code in {401, 403}:
                    rules = False
                elif response.status_code == 200:
                    robots_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if robots_type not in {"", "text/plain"}:
                        raise FetchError("robots_invalid_content_type", "robots.txt was not served as plain text.")
                    parser = urllib.robotparser.RobotFileParser()
                    parser.set_url(robots_url)
                    parser.parse(response.body.decode("utf-8", errors="replace").splitlines())
                    crawl_delay = parser.crawl_delay(self.policy.user_agent) or parser.crawl_delay("*") or 0
                    request_rate = parser.request_rate(self.policy.user_agent) or parser.request_rate("*")
                    if request_rate and request_rate.requests > 0:
                        crawl_delay = max(crawl_delay, request_rate.seconds / request_rate.requests)
                    if crawl_delay > 0:
                        with self._rate_lock:
                            host = parsed.hostname
                            self._domain_min_interval[host] = max(
                                crawl_delay, self._domain_min_interval.get(parsed.hostname, 0.0),
                            )
                            self._domain_next_time[host] = max(
                                self._domain_next_time.get(host, self.clock()), self.clock() + crawl_delay,
                            )
                    rules = parser
                else:
                    raise FetchError("robots_unavailable", f"robots.txt returned HTTP {response.status_code}.")
            except (FetchError, SourcePolicyError) as exc:
                raise FetchError("robots_unavailable", f"Cannot establish robots.txt policy: {exc}",
                                 retryable=getattr(exc, "retryable", False)) from exc
            with self._robots_lock:
                self._robots_cache[origin] = rules
            cached = rules
        if cached is True:
            return True
        if cached is False:
            return False
        request_path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        return bool(cached.can_fetch(self.policy.user_agent, request_path))

    def _request_redirects(
        self,
        initial_url: str,
        *,
        bypass_robots: bool = False,
        allowed_status: set[int] | None = None,
    ) -> tuple[HttpResponse, str, tuple[str, ...], int]:
        current = initial_url
        visited: set[str] = set()
        redirects: list[str] = []
        total_attempts = 0
        for hop in range(self.policy.max_redirects + 1):
            for dns_try in range(self.policy.max_retries + 1):
                try:
                    current, host, port, addresses = self._validated_url(current)
                    break
                except FetchError as exc:
                    total_attempts += 1
                    if not exc.retryable or dns_try >= self.policy.max_retries:
                        exc.attempts = total_attempts
                        exc.redirects = tuple(redirects)
                        exc.final_url = current
                        raise
                    self.sleeper(self._retry_delay(None, dns_try))
            if current in visited:
                raise FetchError("redirect_loop", "Redirect loop detected.", attempts=total_attempts,
                                 redirects=tuple(redirects), final_url=current)
            visited.add(current)
            if self.policy.respect_robots_txt and not bypass_robots and not self._robots_allowed(current):
                raise FetchError("robots_denied", f"robots.txt disallows {current}.", attempts=total_attempts,
                                 redirects=tuple(redirects), final_url=current)

            response = None
            for retry_index in range(self.policy.max_retries + 1):
                self._wait_for_domain(host)
                total_attempts += 1
                try:
                    request = getattr(self.transport, "request", None)
                    if request is None:
                        request = self.transport._request
                    response = request(
                        current, addresses[0], self.policy.timeout_seconds,
                        self.policy.max_response_bytes, self.policy.user_agent,
                    )
                except FetchError as exc:
                    if not exc.attempts:
                        exc.attempts = total_attempts
                    if exc.final_url is None:
                        exc.final_url = current
                    if not exc.redirects:
                        exc.redirects = tuple(redirects)
                    raise
                except (TimeoutError, socket.timeout) as exc:
                    if retry_index < self.policy.max_retries:
                        self.sleeper(self._retry_delay(None, retry_index))
                        continue
                    raise FetchError("timeout", f"Request timed out: {exc}", retryable=True,
                                     attempts=total_attempts, redirects=tuple(redirects), final_url=current) from exc
                except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
                    if retry_index < self.policy.max_retries:
                        self.sleeper(self._retry_delay(None, retry_index))
                        continue
                    raise FetchError("network_error", f"Network request failed: {exc}", retryable=True,
                                     attempts=total_attempts, redirects=tuple(redirects), final_url=current) from exc
                if response.status_code in self._RETRYABLE_STATUS and retry_index < self.policy.max_retries:
                    self.sleeper(self._retry_delay(response, retry_index))
                    continue
                break
            if response is None:
                raise FetchError("network_error", "No HTTP response was received.", attempts=total_attempts)
            if len(response.body) > self.policy.max_response_bytes:
                raise FetchError("response_too_large", "Response exceeds the configured size limit.",
                                 status_code=response.status_code, attempts=total_attempts,
                                 redirects=tuple(redirects), final_url=current)
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location:
                    raise FetchError("redirect_missing_location", "Redirect response has no Location header.",
                                     status_code=response.status_code, attempts=total_attempts,
                                     redirects=tuple(redirects), final_url=current)
                if hop >= self.policy.max_redirects:
                    raise FetchError("too_many_redirects", "Redirect limit exceeded.",
                                     status_code=response.status_code, attempts=total_attempts,
                                     redirects=tuple(redirects), final_url=current)
                current = urllib.parse.urljoin(current, location)
                redirects.append(current)
                continue
            if not (response.status_code == 200 or response.status_code in (allowed_status or set())):
                retryable = response.status_code in self._RETRYABLE_STATUS
                raise FetchError(
                    "http_error", f"HTTP {response.status_code} for {current}.",
                    status_code=response.status_code, retryable=retryable,
                    attempts=total_attempts, redirects=tuple(redirects), final_url=current,
                )
            return response, current, tuple(redirects), total_attempts
        raise FetchError("too_many_redirects", "Redirect limit exceeded.", attempts=total_attempts,
                         redirects=tuple(redirects), final_url=current)

    def _validate_content(self, response: HttpResponse, final_url: str) -> str:
        raw_type = response.headers.get("content-type", "")
        content_type = raw_type.split(";", 1)[0].strip().lower()
        if content_type not in self.policy.allowed_content_types:
            raise FetchError("unsupported_content_type", f"Unsupported Content-Type {raw_type or '(missing)'}.",
                             status_code=response.status_code, final_url=final_url)
        if content_type == "application/pdf" and not response.body.lstrip().startswith(b"%PDF-"):
            raise FetchError("invalid_pdf_signature", "PDF response does not begin with a PDF signature.",
                             status_code=response.status_code, final_url=final_url)
        if content_type in {"text/html", "application/xhtml+xml"} and response.body.lstrip().startswith(b"%PDF-"):
            raise FetchError("content_type_mismatch", "PDF bytes were served as HTML.",
                             status_code=response.status_code, final_url=final_url)
        return content_type

    def _fetch_url_after_authorization(self, url: str) -> tuple[HttpResponse, str, str, tuple[str, ...], int]:
        response, final_url, redirects, attempts = self._request_redirects(url)
        content_type = self._validate_content(response, final_url)
        digest = hashlib.sha256(response.body).hexdigest()
        return response, final_url, content_type, redirects, attempts

    def fetch_url(
        self, registry: "SourceRegistry", directory_id: int, source_id: str, *, force: bool = False,
    ) -> FetchResult:
        """Fetch only a registered active source; URL-only retrieval is intentionally unavailable."""
        return self.fetch_source(registry, directory_id, source_id, force=force)

    def fetch_source(
        self,
        registry: "SourceRegistry",
        directory_id: int,
        source_id: str,
        *,
        force: bool = False,
    ) -> FetchResult:
        if not isinstance(registry, SourceRegistry):
            raise SourceRecordError("A SourceRegistry instance is required for fetch authorization.")
        with registry.source_operation_lock(directory_id, source_id):
            return self._fetch_source_locked(registry, directory_id, source_id, force=force)

    def _fetch_source_locked(
        self,
        registry: "SourceRegistry",
        directory_id: int,
        source_id: str,
        *,
        force: bool = False,
    ) -> FetchResult:
        record = registry.require_active_source(directory_id, source_id)
        try:
            require_campus_identity_review(registry.batch, directory_id, record.get("campus_id"))
        except InvalidTransition as exc:
            raise SourceRecordError(str(exc)) from exc
        if record["batch_id"] != registry.batch_id:
            raise SourceRecordError("Source belongs to a different batch.")
        if not force and record.get("content_sha256"):
            cached_result = self._cached_result(record, registry)
            if cached_result is not None:
                return cached_result

        attempt_at = _utc_now()
        try:
            response, final_url, content_type, redirects, attempts = self._fetch_url_after_authorization(record["source_url"])
            digest = hashlib.sha256(response.body).hexdigest()
            suffix = ".pdf" if content_type == "application/pdf" else ".html"
            relative = self.cache_subdirectory / f"{digest}{suffix}"
            target = registry.batch_directory / relative
            self._store_content(target, response.body, digest)
            attempt = {
                "attempted_at": attempt_at,
                "status": "succeeded",
                "attempts": attempts,
                "http_status": response.status_code,
                "final_url": final_url,
                "redirects": list(redirects),
                "content_type": content_type,
                "content_sha256": digest,
                "error": None,
            }
            registry.record_retrieval(
                directory_id, source_id, attempt,
                retrieval_status="succeeded", last_checked_at=_utc_now(),
                content_type=content_type, content_sha256=digest,
                cache_path=relative.as_posix(), last_modified_date=response.headers.get("last-modified"),
                final_url=final_url, http_status=response.status_code, redirects=list(redirects), error=None,
            )
            return FetchResult(
                registry.batch_id, directory_id, record["campus_id"], source_id,
                record["source_url"], final_url, content_type, digest,
                relative.as_posix(), response.status_code, attempts, redirects, False,
            )
        except (FetchError, SourcePolicyError) as exc:
            error_code = getattr(exc, "code", "policy_error")
            error_attempts = getattr(exc, "attempts", 0)
            error_status = getattr(exc, "status_code", None)
            error_url = getattr(exc, "final_url", None)
            error_redirects = getattr(exc, "redirects", ())
            error_retryable = getattr(exc, "retryable", False)
            attempt = {
                "attempted_at": attempt_at,
                "status": "failed",
                "attempts": error_attempts,
                "http_status": error_status,
                "final_url": error_url,
                "redirects": list(error_redirects),
                "content_type": None,
                "content_sha256": None,
                "error": {"code": error_code, "message": str(exc), "retryable": error_retryable},
            }
            registry.record_retrieval(
                directory_id, source_id, attempt,
                retrieval_status=("unsupported_content" if error_code.startswith(("unsupported_", "invalid_pdf", "content_type"))
                                  else "blocked_robots" if error_code.startswith("robots_")
                                  else "blocked_policy" if isinstance(exc, SourcePolicyError)
                                  else "failed"),
                last_checked_at=_utc_now(), error=attempt["error"],
            )
            raise

    def _cached_result(self, record: dict[str, Any], registry: "SourceRegistry") -> FetchResult | None:
        digest = record.get("content_sha256")
        content_type = record.get("content_type")
        if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
            return None
        suffix = ".pdf" if content_type == "application/pdf" else ".html"
        relative_text = record.get("cache_path")
        if not isinstance(relative_text, str) or relative_text.startswith(("/", "\\")):
            raise CacheIntegrityError("Registry cache path is missing or unsafe.")
        relative = Path(relative_text)
        if ".." in relative.parts or relative.name != f"{digest}{suffix}":
            raise CacheIntegrityError("Registry cache path does not match its content hash.")
        path = registry.batch_directory / relative
        if not path.exists():
            return None
        body = path.read_bytes()
        if hashlib.sha256(body).hexdigest() != digest:
            raise CacheIntegrityError(f"Cached content hash mismatch: {path}")
        return FetchResult(
            registry.batch_id, record["college_directory_id"], record["campus_id"], record["source_id"],
            record["source_url"], record.get("last_final_url") or record["source_url"],
            content_type, digest, relative.as_posix(), record.get("last_http_status") or 200,
            0, tuple(record.get("last_redirects") or ()), True,
        )

    def _store_content(self, path: Path, body: bytes, digest: str) -> None:
        if hashlib.sha256(body).hexdigest() != digest:
            raise CacheIntegrityError("Refusing to cache bytes whose digest does not match.")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.read_bytes() != body:
                raise CacheIntegrityError(f"Content-addressed cache collision at {path}.")
            return
        descriptor, temporary_name = tempfile.mkstemp(prefix=".fetch-", suffix=".tmp", dir=path.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != body:
                    raise CacheIntegrityError(f"Content-addressed cache collision at {path}.")
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass


class SourceRegistry:
    """Per-college JSON registries stored below an existing Step 19 batch."""

    def __init__(self, batch: Any):
        self.batch = batch
        self.batch_directory = Path(batch.directory)
        manifest = batch.manifest
        self.batch_id = manifest["batch_id"]
        self._colleges: dict[int, dict[str, Any]] = {}
        for college in manifest["colleges"]:
            directory_id = college["directory_id"]
            expected = f"colleges/directory_{directory_id}__campus_{college['campus_id'] or 'unresolved'}"
            if college.get("workspace") != expected:
                raise SourceRecordError(f"Batch manifest contains an unsafe workspace for college {directory_id}.")
            self._colleges[directory_id] = college

    def _path(self, directory_id: int) -> Path:
        college = self._colleges.get(directory_id)
        if college is None:
            raise SourceRecordError(f"Unknown college directory ID {directory_id} in this batch.")
        return self.batch_directory / Path(college["workspace"]) / "source_registry.json"

    def _lock_path(self, directory_id: int) -> Path:
        return self._path(directory_id).with_name(".source_registry.lock")

    def source_operation_lock(self, directory_id: int, source_id: str):
        if (isinstance(directory_id, bool) or not isinstance(directory_id, int)
                or directory_id not in self._colleges
                or not isinstance(source_id, str) or not _SOURCE_ID_PATTERN.fullmatch(source_id)):
            raise SourceRecordError("Invalid college/source identity for source operation lock.")
        path = self._path(directory_id).with_name(f".{source_id}.lock")
        return _registry_file_lock(path)

    def initialize(self) -> None:
        """Create missing empty per-college registries; validate existing files."""
        for directory_id, college in self._colleges.items():
            path = self._path(directory_id)
            payload = {
                "schema_version": REGISTRY_SCHEMA,
                "quarantine_schema_version": QUARANTINE_SCHEMA,
                "batch_id": self.batch_id,
                "college_directory_id": directory_id,
                "campus_id": college["campus_id"],
                "institution_name": college.get("institution_name"),
                "sources": [],
                "conflicts": [],
                "conflict_head_sha256": "0" * 64,
            }
            path.parent.mkdir(parents=True, exist_ok=True)
            if not self._create_new(path, payload):
                self._load(directory_id)
                continue

    def _load(self, directory_id: int) -> dict[str, Any]:
        path = self._path(directory_id)
        try:
            with path.open("r", encoding="utf-8") as stream:
                registry = json.load(stream, object_pairs_hook=_reject_duplicate_json_keys)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise SourceRecordError(f"Cannot read source registry for college {directory_id}: {exc}") from exc
        college = self._colleges[directory_id]
        if (
            not isinstance(registry, dict)
            or registry.get("schema_version") != REGISTRY_SCHEMA
            or registry.get("batch_id") != self.batch_id
            or registry.get("college_directory_id") != directory_id
            or registry.get("campus_id") != college.get("campus_id")
            or registry.get("institution_name") != college.get("institution_name")
            or not isinstance(registry.get("sources"), list)
        ):
            raise SourceRecordError(f"Source registry identity/schema mismatch for college {directory_id}.")
        quarantine_enabled = registry.get("quarantine_schema_version") == QUARANTINE_SCHEMA
        expected_registry_keys = {
            "schema_version", "quarantine_schema_version", "batch_id", "college_directory_id",
            "campus_id", "institution_name", "sources", "conflicts", "conflict_head_sha256",
        } if quarantine_enabled else {
            "schema_version", "batch_id", "college_directory_id", "campus_id", "institution_name", "sources",
        }
        if set(registry) != expected_registry_keys:
            raise SourceRecordError("Source registry keys differ from the strict schema.")
        if quarantine_enabled and not isinstance(registry.get("conflicts"), list):
            raise SourceRecordError("Source quarantine conflict list is missing or malformed.")
        if registry.get("quarantine_schema_version") not in (None, QUARANTINE_SCHEMA):
            raise SourceRecordError("Unsupported source quarantine schema version.")
        seen = set()
        for source in registry["sources"]:
            self._validate_source(source, directory_id, require_lifecycle=quarantine_enabled)
            if source["source_id"] in seen:
                raise SourceRecordError(f"Duplicate source_id in college {directory_id} registry.")
            seen.add(source["source_id"])
        if quarantine_enabled:
            self._validate_conflicts(registry["conflicts"], registry["sources"], directory_id)
            expected_head = registry["conflicts"][-1]["event_hash"] if registry["conflicts"] else "0" * 64
            if registry.get("conflict_head_sha256") != expected_head:
                raise SourceRecordError("Source conflict head does not match its retained local event chain.")
        return registry

    def _validate_source(self, source: Any, directory_id: int, *, require_lifecycle: bool = False) -> None:
        if not isinstance(source, dict):
            raise SourceRecordError("Source entry must be an object.")
        legacy_keys = {
            "source_id", "batch_id", "college_directory_id", "campus_id", "institution_name",
            "source_url", "canonical_url", "source_domain", "source_type_claim",
            "domain_relationship_claim", "domain_review_status", "classification_evidence",
            "discovery_method", "discovered_at", "last_discovered_at", "publication_date",
            "last_modified_date", "document_version", "retrieval_status", "content_type",
            "content_sha256", "cache_path", "last_checked_at", "last_final_url",
            "last_http_status", "last_redirects", "error", "discovery_history", "retrieval_attempts",
        }
        current_keys = legacy_keys | {
            "source_status", "registered_metadata", "metadata_version", "metadata_sha256",
        }
        if set(source) != (current_keys if require_lifecycle else legacy_keys):
            expected = current_keys if require_lifecycle else legacy_keys
            raise SourceRecordError(
                f"Source record keys differ from the strict schema: missing={sorted(expected-set(source))}; "
                f"extra={sorted(set(source)-expected)}."
            )
        if source.get("college_directory_id") != directory_id or source.get("batch_id") != self.batch_id:
            raise SourceRecordError("Source entry crosses its batch or college boundary.")
        college = self._colleges[directory_id]
        if source.get("campus_id") != college.get("campus_id") or source.get("institution_name") != college.get("institution_name"):
            raise SourceRecordError("Source entry campus/institution mapping differs from its batch college.")
        if source.get("source_type_claim") not in SOURCE_TYPES:
            raise SourceRecordError("Source entry has an unsupported source_type_claim.")
        if source.get("domain_relationship_claim") not in DOMAIN_RELATIONSHIP_CLAIMS:
            raise SourceRecordError("Source entry has an invalid domain_relationship_claim.")
        if source.get("domain_review_status") != "unreviewed":
            raise SourceRecordError("Source registry cannot auto-approve domain classifications.")
        if source.get("retrieval_status") not in RETRIEVAL_STATUSES:
            raise SourceRecordError("Source entry has an invalid retrieval_status.")
        if not isinstance(source.get("retrieval_attempts"), list) or not isinstance(source.get("discovery_history"), list):
            raise SourceRecordError("Source retrieval/discovery history must be lists.")
        if not source["discovery_history"]:
            raise SourceRecordError("Source must retain at least one discovery observation.")
        if not isinstance(source.get("source_id"), str) or not _SOURCE_ID_PATTERN.fullmatch(source["source_id"]):
            raise SourceRecordError("Source entry has an invalid source_id.")
        canonical, host = _canonical_source_url(source.get("source_url"))
        if source.get("canonical_url") != canonical or source.get("source_domain") != host:
            raise SourceRecordError("Source URL, canonical URL, and source domain are inconsistent.")
        expected_id = "src_" + hashlib.sha256(
            f"{self.batch_id}\0{directory_id}\0{canonical}".encode("utf-8")
        ).hexdigest()[:24]
        if source["source_id"] != expected_id:
            raise SourceRecordError("Source ID does not match its stable batch/college/URL identity.")
        content_digest = source.get("content_sha256")
        if content_digest is not None and (
            not isinstance(content_digest, str) or not _SHA256_PATTERN.fullmatch(content_digest)
        ):
            raise SourceRecordError("Source entry content hash is invalid.")
        cache_path = source.get("cache_path")
        if cache_path is not None:
            if not isinstance(cache_path, str):
                raise SourceRecordError("Source cache_path must be text or null.")
            relative = Path(cache_path)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or content_digest is None
                or relative.name not in {
                    f"{content_digest}.html", f"{content_digest}.pdf",
                }
            ):
                raise SourceRecordError("Source cache_path is unsafe or inconsistent with its content hash.")
        for observation in source["discovery_history"]:
            if not isinstance(observation, dict):
                raise SourceRecordError("Discovery history entries must be objects.")
            _validate_timestamp(observation.get("discovered_at"), "discovery_history.discovered_at")
            if observation.get("source_type_claim") not in SOURCE_TYPES:
                raise SourceRecordError("Discovery history has an invalid source_type_claim.")
            if observation.get("domain_relationship_claim") not in DOMAIN_RELATIONSHIP_CLAIMS:
                raise SourceRecordError("Discovery history has an invalid domain relationship claim.")
            if not isinstance(observation.get("discovery_method"), str) or not observation["discovery_method"].strip():
                raise SourceRecordError("Discovery history is missing discovery_method.")
        if source.get("discovery_method") != source["discovery_history"][0].get("discovery_method"):
            raise SourceRecordError("Source discovery_method differs from its initial discovery history.")
        if source.get("discovered_at") != source["discovery_history"][0].get("discovered_at"):
            raise SourceRecordError("Source discovered_at differs from its initial discovery history.")
        if source.get("last_discovered_at") != source["discovery_history"][-1].get("discovered_at"):
            raise SourceRecordError("Source last_discovered_at differs from discovery history.")
        for attempt in source["retrieval_attempts"]:
            if not isinstance(attempt, dict) or attempt.get("status") not in {"succeeded", "failed"}:
                raise SourceRecordError("Retrieval history contains a malformed attempt.")
            _validate_timestamp(attempt.get("attempted_at"), "retrieval_attempt.attempted_at")
            if isinstance(attempt.get("attempts"), bool) or not isinstance(attempt.get("attempts"), int):
                raise SourceRecordError("Retrieval attempt count must be an integer.")
        if source.get("last_checked_at") is not None:
            _validate_timestamp(source["last_checked_at"], "last_checked_at")
        error = source.get("error")
        if error is not None and (
            not isinstance(error, dict)
            or not isinstance(error.get("code"), str)
            or not isinstance(error.get("message"), str)
            or not isinstance(error.get("retryable"), bool)
        ):
            raise SourceRecordError("Source error details are malformed.")
        if source.get("retrieval_status") == "succeeded":
            if source.get("content_type") not in {"text/html", "application/xhtml+xml", "application/pdf"}:
                raise SourceRecordError("Successful source has no supported content_type.")
            if source.get("content_sha256") is None or not isinstance(source.get("cache_path"), str):
                raise SourceRecordError("Successful source is missing its content hash or cache path.")
        if require_lifecycle:
            if source.get("source_status") not in SOURCE_STATUSES:
                raise SourceRecordError("Source is missing a valid quarantine lifecycle status.")
            registered = source.get("registered_metadata")
            if not isinstance(registered, dict) or set(registered) != {
                "source_type_claim", "domain_relationship_claim", "publication_date",
                "last_modified_date", "document_version", "classification_evidence",
            }:
                raise SourceRecordError("Source registered metadata snapshot is missing.")
            if (registered.get("source_type_claim") not in SOURCE_TYPES
                    or registered.get("domain_relationship_claim") not in DOMAIN_RELATIONSHIP_CLAIMS):
                raise SourceRecordError("Source registered metadata claims are invalid.")
            if any(registered.get(key) is not None and not isinstance(registered.get(key), str) for key in (
                "publication_date", "last_modified_date", "document_version", "classification_evidence",
            )):
                raise SourceRecordError("Source registered metadata contains invalid field types.")
            version, digest = _metadata_identity(_metadata(source))
            if source.get("metadata_version") != version or source.get("metadata_sha256") != digest:
                raise SourceRecordError("Source metadata version or digest is inconsistent.")

    def _validate_conflicts(self, conflicts: Any, sources: list[dict[str, Any]], directory_id: int) -> None:
        if not isinstance(conflicts, list):
            raise SourceRecordError("Source conflict records must be a list.")
        by_id = {row["source_id"]: row for row in sources}
        seen: set[str] = set()
        required = {
            "conflict_id", "batch_id", "college_directory_id", "source_id", "canonical_url",
            "original_metadata_version", "original_metadata_sha256", "proposed_metadata_version",
            "proposed_metadata_sha256", "original_metadata", "proposed_metadata", "conflict_reason",
            "detected_at", "status", "state_history", "sequence", "previous_event_hash", "event_hash",
        }
        for conflict in conflicts:
            if not isinstance(conflict, dict) or set(conflict) != required:
                raise SourceRecordError("Source conflict record does not match the strict schema.")
            source = by_id.get(conflict.get("source_id"))
            if (source is None or conflict.get("batch_id") != self.batch_id
                    or conflict.get("college_directory_id") != directory_id
                    or conflict.get("canonical_url") != source.get("canonical_url")):
                raise SourceRecordError("Source conflict record crosses its batch, college, or source boundary.")
            if conflict.get("status") != "quarantined":
                raise SourceRecordError("Conflict record must remain quarantined; resolution is not supported.")
            position = len(seen) + 1
            previous = "0" * 64 if position == 1 else conflicts[position - 2].get("event_hash")
            if conflict.get("sequence") != position or conflict.get("previous_event_hash") != previous:
                raise SourceRecordError("Source conflict event chain has a sequence or predecessor mismatch.")
            event_body = {key: value for key, value in conflict.items() if key != "event_hash"}
            expected_event_hash = hashlib.sha256(_canonical_bytes(event_body)).hexdigest()
            if conflict.get("event_hash") != expected_event_hash:
                raise SourceRecordError("Source conflict event failed its local SHA-256 consistency check.")
            for field in ("original_metadata_sha256", "proposed_metadata_sha256"):
                if not isinstance(conflict.get(field), str) or not _SHA256_PATTERN.fullmatch(conflict[field]):
                    raise SourceRecordError(f"Conflict {field} is invalid.")
            if not isinstance(conflict.get("conflict_reason"), str) or not conflict["conflict_reason"].strip():
                raise SourceRecordError("Conflict reason is required.")
            _validate_timestamp(conflict.get("detected_at"), "conflict.detected_at")
            for meta_field, version_field, digest_field in (
                ("original_metadata", "original_metadata_version", "original_metadata_sha256"),
                ("proposed_metadata", "proposed_metadata_version", "proposed_metadata_sha256"),
            ):
                metadata = conflict.get(meta_field)
                if not isinstance(metadata, dict) or set(metadata) != {
                    "source_type_claim", "domain_relationship_claim", "publication_date",
                    "last_modified_date", "document_version", "classification_evidence",
                }:
                    raise SourceRecordError(f"Conflict {meta_field} has an invalid schema.")
                version, digest = _metadata_identity(metadata)
                if conflict.get(version_field) != version or conflict.get(digest_field) != digest:
                    raise SourceRecordError(f"Conflict {meta_field} digest/version mismatch.")
            if (conflict["original_metadata"] != source.get("registered_metadata")
                    or conflict["original_metadata_version"] != source.get("metadata_version")
                    or conflict["original_metadata_sha256"] != source.get("metadata_sha256")):
                raise SourceRecordError("Conflict original metadata does not match the source's registered baseline.")
            if conflict["proposed_metadata_sha256"] == conflict["original_metadata_sha256"]:
                raise SourceRecordError("Conflict proposed metadata must differ from the registered baseline.")
            history = conflict.get("state_history")
            if (not isinstance(history, list) or len(history) != 2
                    or not isinstance(history[0], dict) or set(history[0]) != {"state", "occurred_at"}
                    or history[0] != {"state": "detected", "occurred_at": conflict["detected_at"]}
                    or not isinstance(history[1], dict) or set(history[1]) != {"state", "occurred_at"}
                    or history[1].get("state") != "quarantined"):
                raise SourceRecordError("Conflict lifecycle must be detected then quarantined.")
            _validate_timestamp(history[1].get("occurred_at"), "conflict.quarantined_at")
            expected_id = self._conflict_id(conflict)
            if conflict.get("conflict_id") != expected_id or expected_id in seen:
                raise SourceRecordError("Conflict ID is invalid or duplicated.")
            if source.get("source_status") != "quarantined":
                raise SourceRecordError("A source with a recorded conflict must remain quarantined.")
            seen.add(expected_id)

    def _conflict_id(self, conflict: dict[str, Any]) -> str:
        identity = {
            "batch_id": conflict.get("batch_id"),
            "college_directory_id": conflict.get("college_directory_id"),
            "source_id": conflict.get("source_id"),
            "canonical_url": conflict.get("canonical_url"),
            "original_metadata_sha256": conflict.get("original_metadata_sha256"),
            "proposed_metadata_sha256": conflict.get("proposed_metadata_sha256"),
            "conflict_reason": conflict.get("conflict_reason"),
        }
        return "conflict_" + hashlib.sha256(_canonical_bytes(identity)).hexdigest()[:24]

    @staticmethod
    def _atomic_save(path: Path, payload: dict[str, Any]) -> None:
        content = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass

    @staticmethod
    def _create_new(path: Path, payload: dict[str, Any]) -> bool:
        """Atomically publish a complete registry only if the path is absent."""
        content = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
                return True
            except FileExistsError:
                return False
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass

    def register_source(
        self,
        directory_id: int,
        source_url: str,
        *,
        source_type_claim: str,
        discovery_method: str,
        domain_relationship_claim: str = "unreviewed",
        publication_date: str | None = None,
        last_modified_date: str | None = None,
        document_version: str | None = None,
        classification_evidence: str | None = None,
        discovered_at: str | None = None,
    ) -> dict[str, Any]:
        college = self._colleges.get(directory_id)
        if college is None:
            raise SourceRecordError(f"Unknown college directory ID {directory_id} in this batch.")
        try:
            require_campus_identity_review(self.batch, directory_id, college.get("campus_id"))
        except InvalidTransition as exc:
            raise SourceRecordError(str(exc)) from exc
        if source_type_claim not in SOURCE_TYPES:
            raise SourceRecordError(f"source_type_claim must be one of {sorted(SOURCE_TYPES)}.")
        if domain_relationship_claim not in DOMAIN_RELATIONSHIP_CLAIMS:
            raise SourceRecordError("Unsupported domain_relationship_claim.")
        if not isinstance(discovery_method, str) or not discovery_method.strip():
            raise SourceRecordError("discovery_method is required.")
        if classification_evidence is not None and not isinstance(classification_evidence, str):
            raise SourceRecordError("classification_evidence must be text or null.")
        canonical, host = _canonical_source_url(source_url)
        source_id = "src_" + hashlib.sha256(
            f"{self.batch_id}\0{directory_id}\0{canonical}".encode("utf-8")
        ).hexdigest()[:24]
        discovered_at = discovered_at or _utc_now()
        _validate_timestamp(discovered_at, "discovered_at")
        for label, value in (("publication_date", publication_date), ("last_modified_date", last_modified_date)):
            if value is not None and not isinstance(value, str):
                raise SourceRecordError(f"{label} must be text or null.")
        if document_version is not None and not isinstance(document_version, str):
            raise SourceRecordError("document_version must be text or null.")

        with self.source_operation_lock(directory_id, source_id), _registry_file_lock(self._lock_path(directory_id)):
            path = self._path(directory_id)
            if not path.exists():
                self.initialize_one(directory_id)
            registry = self._load(directory_id)
            self._enable_quarantine(registry)
            existing = next((source for source in registry["sources"] if source["canonical_url"] == canonical), None)
            observation = {
                "discovered_at": discovered_at,
                "source_type_claim": source_type_claim,
                "domain_relationship_claim": domain_relationship_claim,
                "discovery_method": discovery_method.strip(),
                "publication_date": publication_date,
                "last_modified_date": last_modified_date,
                "document_version": document_version,
                "classification_evidence": classification_evidence,
            }
            if existing is not None:
                existing["discovery_history"].append(observation)
                existing["last_discovered_at"] = discovered_at
                proposed_metadata = {
                    "source_type_claim": source_type_claim,
                    "domain_relationship_claim": domain_relationship_claim,
                    "publication_date": publication_date,
                    "last_modified_date": last_modified_date,
                    "document_version": document_version,
                    "classification_evidence": classification_evidence,
                }
                original_metadata = _metadata(existing)
                if proposed_metadata != original_metadata:
                    self._record_conflict_locked(
                        registry, existing, proposed_metadata,
                        "Repeated source discovery proposed metadata that differs from the preserved original metadata.",
                    )
                self._atomic_save(path, registry)
                return json.loads(json.dumps(existing))

            college = self._colleges[directory_id]
            record = {
                "source_id": source_id,
                "batch_id": self.batch_id,
                "college_directory_id": directory_id,
                "campus_id": college.get("campus_id"),
                "institution_name": college.get("institution_name"),
                "source_url": source_url.strip(),
                "canonical_url": canonical,
                "source_domain": host,
                "source_type_claim": source_type_claim,
                "domain_relationship_claim": domain_relationship_claim,
                "domain_review_status": "unreviewed",
                "classification_evidence": classification_evidence,
                "discovery_method": discovery_method.strip(),
                "discovered_at": discovered_at,
                "last_discovered_at": discovered_at,
                "publication_date": publication_date,
                "last_modified_date": last_modified_date,
                "document_version": document_version,
                "retrieval_status": "not_retrieved",
                "content_type": None,
                "content_sha256": None,
                "cache_path": None,
                "last_checked_at": None,
                "last_final_url": None,
                "last_http_status": None,
                "last_redirects": [],
                "error": None,
                "discovery_history": [observation],
                "retrieval_attempts": [],
                "source_status": "active",
                "registered_metadata": {
                    "source_type_claim": source_type_claim,
                    "domain_relationship_claim": domain_relationship_claim,
                    "publication_date": publication_date,
                    "last_modified_date": last_modified_date,
                    "document_version": document_version,
                    "classification_evidence": classification_evidence,
                },
                "metadata_version": None,
                "metadata_sha256": None,
            }
            record["metadata_version"], record["metadata_sha256"] = _metadata_identity(_metadata(record))
            self._validate_source(record, directory_id, require_lifecycle=True)
            registry["sources"].append(record)
            self._atomic_save(path, registry)
            return json.loads(json.dumps(record))

    def initialize_one(self, directory_id: int) -> None:
        college = self._colleges.get(directory_id)
        if college is None:
            raise SourceRecordError(f"Unknown college directory ID {directory_id}.")
        path = self._path(directory_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": REGISTRY_SCHEMA,
            "quarantine_schema_version": QUARANTINE_SCHEMA,
            "batch_id": self.batch_id,
            "college_directory_id": directory_id,
            "campus_id": college.get("campus_id"),
            "institution_name": college.get("institution_name"),
            "sources": [],
            "conflicts": [],
            "conflict_head_sha256": "0" * 64,
        }
        if not self._create_new(path, payload):
            self._load(directory_id)
            return

    def list_sources(self, directory_id: int) -> list[dict[str, Any]]:
        return json.loads(json.dumps(self._load(directory_id)["sources"]))

    def list_active_sources(self, directory_id: int) -> list[dict[str, Any]]:
        registry = self._load(directory_id)
        # Legacy registries have no authenticated lifecycle state; absence is not activation.
        if registry.get("quarantine_schema_version") != QUARANTINE_SCHEMA:
            return []
        return json.loads(json.dumps([
            source for source in registry["sources"] if source.get("source_status") == "active"
        ]))

    def require_active_source(self, directory_id: int, source_id: str) -> dict[str, Any]:
        registry = self._load(directory_id)
        if registry.get("quarantine_schema_version") != QUARANTINE_SCHEMA:
            raise SourceRecordError("Source quarantine state is missing; source is not active.")
        source = next((row for row in registry["sources"] if row.get("source_id") == source_id), None)
        if source is None:
            raise SourceRecordError(f"Unknown source ID {source_id!r} for college directory ID {directory_id}.")
        if source.get("source_status") != "active":
            raise SourceRecordError(f"Source {source_id} is quarantined and cannot be used.")
        return json.loads(json.dumps(source))

    def require_active_source_for_url(self, directory_id: int, source_url: str) -> dict[str, Any]:
        """Resolve legacy URL provenance to exactly one current active registry record."""
        canonical, _ = _canonical_source_url(source_url)
        registry = self._load(directory_id)
        if registry.get("quarantine_schema_version") != QUARANTINE_SCHEMA:
            raise SourceRecordError("Source quarantine state is missing; legacy provenance is not active.")
        matches = [row for row in registry["sources"] if row.get("canonical_url") == canonical]
        if len(matches) != 1:
            raise SourceRecordError("Legacy source URL does not resolve to exactly one registry record.")
        return self.require_active_source(directory_id, matches[0]["source_id"])

    def list_conflicts(self, directory_id: int) -> list[dict[str, Any]]:
        registry = self._load(directory_id)
        if registry.get("quarantine_schema_version") != QUARANTINE_SCHEMA:
            raise SourceRecordError("Source quarantine state is missing or unreadable.")
        return json.loads(json.dumps(registry["conflicts"]))

    def _enable_quarantine(self, registry: dict[str, Any]) -> None:
        if registry.get("quarantine_schema_version") == QUARANTINE_SCHEMA:
            return
        # Existing source entries cannot be assumed conflict-free. Preserve them as inactive.
        for source in registry["sources"]:
            metadata = _metadata(source)
            metadata_version, metadata_sha256 = _metadata_identity(metadata)
            source["source_status"] = "quarantined"
            source["registered_metadata"] = metadata
            source["metadata_version"] = metadata_version
            source["metadata_sha256"] = metadata_sha256
        registry["quarantine_schema_version"] = QUARANTINE_SCHEMA
        registry["conflicts"] = []
        registry["conflict_head_sha256"] = "0" * 64

    def _record_conflict_locked(
        self,
        registry: dict[str, Any],
        source: dict[str, Any],
        proposed_metadata: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        if not isinstance(reason, str) or not reason.strip():
            raise SourceRecordError("Conflict reason is required.")
        expected_keys = {
            "source_type_claim", "domain_relationship_claim", "publication_date",
            "last_modified_date", "document_version", "classification_evidence",
        }
        if not isinstance(proposed_metadata, dict) or set(proposed_metadata) != expected_keys:
            raise SourceRecordError("Proposed conflict metadata does not match its strict schema.")
        if proposed_metadata["source_type_claim"] not in SOURCE_TYPES:
            raise SourceRecordError("Proposed source_type_claim is invalid.")
        if proposed_metadata["domain_relationship_claim"] not in DOMAIN_RELATIONSHIP_CLAIMS:
            raise SourceRecordError("Proposed domain_relationship_claim is invalid.")
        for key in ("publication_date", "last_modified_date", "document_version", "classification_evidence"):
            if proposed_metadata[key] is not None and not isinstance(proposed_metadata[key], str):
                raise SourceRecordError(f"Proposed {key} must be text or null.")
        detected_at = _utc_now()
        _validate_timestamp(detected_at, "conflict.detected_at")
        original = _metadata(source)
        original_version, original_digest = _metadata_identity(original)
        proposed_version, proposed_digest = _metadata_identity(proposed_metadata)
        if proposed_digest == original_digest:
            raise SourceRecordError("Proposed metadata is identical to the preserved metadata; no conflict exists.")
        conflict = {
            "conflict_id": "",
            "batch_id": self.batch_id,
            "college_directory_id": source["college_directory_id"],
            "source_id": source["source_id"],
            "canonical_url": source["canonical_url"],
            "original_metadata_version": original_version,
            "original_metadata_sha256": original_digest,
            "proposed_metadata_version": proposed_version,
            "proposed_metadata_sha256": proposed_digest,
            "original_metadata": original,
            "proposed_metadata": json.loads(json.dumps(proposed_metadata)),
            "conflict_reason": reason.strip(),
            "detected_at": detected_at,
            "status": "quarantined",
            "state_history": [
                {"state": "detected", "occurred_at": detected_at},
                {"state": "quarantined", "occurred_at": _utc_now()},
            ],
        }
        conflict["conflict_id"] = self._conflict_id(conflict)
        prior = next((row for row in registry["conflicts"] if row["conflict_id"] == conflict["conflict_id"]), None)
        source["source_status"] = "quarantined"
        if prior is None:
            conflict["sequence"] = len(registry["conflicts"]) + 1
            conflict["previous_event_hash"] = (
                registry["conflicts"][-1]["event_hash"] if registry["conflicts"] else "0" * 64
            )
            conflict["event_hash"] = hashlib.sha256(_canonical_bytes(conflict)).hexdigest()
            registry["conflicts"].append(conflict)
            registry["conflict_head_sha256"] = conflict["event_hash"]
            return conflict
        return prior

    def record_metadata_conflict(
        self,
        directory_id: int,
        source_id: str,
        proposed_metadata: dict[str, Any],
        *,
        reason: str,
    ) -> dict[str, Any]:
        with self.source_operation_lock(directory_id, source_id), _registry_file_lock(self._lock_path(directory_id)):
            registry = self._load(directory_id)
            self._enable_quarantine(registry)
            source = next((row for row in registry["sources"] if row["source_id"] == source_id), None)
            if source is None:
                raise SourceRecordError(f"Unknown source ID {source_id!r}.")
            conflict = self._record_conflict_locked(
                registry, source, proposed_metadata, reason,
            )
            self._atomic_save(self._path(directory_id), registry)
            return json.loads(json.dumps(conflict))

    def get_source(self, directory_id: int, source_id: str) -> dict[str, Any]:
        for source in self._load(directory_id)["sources"]:
            if source.get("source_id") == source_id:
                return json.loads(json.dumps(source))
        raise SourceRecordError(f"Unknown source ID {source_id!r} for college directory ID {directory_id}.")

    def record_retrieval(
        self,
        directory_id: int,
        source_id: str,
        attempt: dict[str, Any],
        *,
        retrieval_status: str,
        last_checked_at: str,
        content_type: str | None = None,
        content_sha256: str | None = None,
        cache_path: str | None = None,
        last_modified_date: str | None = None,
        final_url: str | None = None,
        http_status: int | None = None,
        redirects: list[str] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        if retrieval_status not in RETRIEVAL_STATUSES - {"not_retrieved"}:
            raise SourceRecordError("Invalid retrieval status.")
        _validate_timestamp(last_checked_at, "last_checked_at")
        _validate_timestamp(attempt.get("attempted_at"), "attempt.attempted_at")
        if content_sha256 is not None and not _SHA256_PATTERN.fullmatch(content_sha256):
            raise SourceRecordError("Invalid content SHA-256.")

        with _registry_file_lock(self._lock_path(directory_id)):
            registry = self._load(directory_id)
            record = next((row for row in registry["sources"] if row["source_id"] == source_id), None)
            if record is None:
                raise SourceRecordError(f"Unknown source ID {source_id!r}.")
            if (registry.get("quarantine_schema_version") != QUARANTINE_SCHEMA
                    or record.get("source_status") != "active"):
                raise SourceRecordError(f"Source {source_id} is quarantined or lacks quarantine state.")
            record["retrieval_attempts"].append(json.loads(json.dumps(attempt)))
            record["retrieval_status"] = retrieval_status
            record["last_checked_at"] = last_checked_at
            record["error"] = json.loads(json.dumps(error)) if error else None
            if content_type is not None:
                record["content_type"] = content_type
            if content_sha256 is not None:
                record["content_sha256"] = content_sha256
            if cache_path is not None:
                record["cache_path"] = cache_path
            if last_modified_date is not None:
                record["last_modified_date"] = last_modified_date
            if final_url is not None:
                record["last_final_url"] = final_url
            if http_status is not None:
                record["last_http_status"] = http_status
            if redirects is not None:
                record["last_redirects"] = list(redirects)
            self._atomic_save(self._path(directory_id), registry)


def _validate_timestamp(value: Any, label: str) -> None:
    if not isinstance(value, str):
        raise SourceRecordError(f"{label} must be an ISO-8601 timestamp with timezone.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SourceRecordError(f"{label} is not a valid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise SourceRecordError(f"{label} must include a timezone.")


@contextmanager
def _registry_file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

