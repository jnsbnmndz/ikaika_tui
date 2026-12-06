"""Published releases, read over HTTP from a GitHub-shaped API."""

import asyncio
import fnmatch
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from company_tui.domain.updates import (
    USER_AGENT,
    AssetDownloadPort,
    Release,
    ReleaseFeedError,
    ReleaseFeedPort,
    UpdateSource,
)

ALLOWED_SCHEMES = ("http", "https")
"""What a release URL may be, checked before it is opened."""

SYSTEM_CA_BUNDLES: tuple[str, ...] = (
    "/etc/ssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
)
"""Standard POSIX root CA bundles for frozen builds whose OpenSSL points at a build-host path."""


def build_ssl_context(
    *,
    candidates: tuple[str, ...] = SYSTEM_CA_BUNDLES,
    default_context_factory: Callable[[], ssl.SSLContext] = ssl.create_default_context,
    environ: Mapping[str, str] | None = None,
) -> ssl.SSLContext:
    """Return a verifying TLS context, falling back to system CA bundles when OpenSSL loaded none.

    PyInstaller binaries frozen with Homebrew or uv standalone CPython inherit the build runner's
    compile-time OPENSSLDIR, which often does not exist on the target macOS or Linux machine.
    `ssl.create_default_context()` then succeeds with zero CA certificates and every HTTPS request
    fails with `CERTIFICATE_VERIFY_FAILED`. Explicit `SSL_CERT_FILE`/`SSL_CERT_DIR` settings win;
    otherwise the first readable system CA bundle populates the store without relaxing verification.
    """
    context = default_context_factory()
    if context.cert_store_stats().get("x509_ca", 0) > 0:
        return context

    env = os.environ if environ is None else environ
    explicit_dir = env.get("SSL_CERT_DIR", "").strip()
    if explicit_dir and Path(explicit_dir).is_dir():
        return context

    for bundle in candidates:
        path = Path(bundle)
        if not path.is_file():
            continue
        try:
            context.load_verify_locations(cafile=str(path))
        except (OSError, ssl.SSLError):
            continue
        if context.cert_store_stats().get("x509_ca", 0) > 0:
            return context

    try:
        import certifi
    except ImportError:
        return context

    try:
        context.load_verify_locations(cafile=certifi.where())
    except (OSError, ssl.SSLError):
        pass
    return context


def require_http(url: str) -> None:
    """Refuse anything `urlopen` would accept that is not a web request.

    `api_base` is guarded by `UpdateSource.problem`, but an asset URL is read out
    of the feed's own response - so the one URL nothing here chose is also the one
    whose file is handed to Windows to execute. `file:` and `ftp:` are schemes
    `urlopen` supports and this has no use for.
    """
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise urllib.error.URLError(f"'{scheme or url}' is not an http or https URL")


TIMEOUT_SECONDS = 15
"""Long enough for a slow connection, short enough that a hung request does not."""

MAX_BYTES = 4 * 1024 * 1024
"""A releases listing is tens of kilobytes. Capped so a wrong `api_base` pointed."""

class HttpReleaseFeed(ReleaseFeedPort):
    def __init__(
        self,
        timeout: int = TIMEOUT_SECONDS,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._timeout = timeout
        self._ssl_context = ssl_context

    def _context(self) -> ssl.SSLContext:
        if self._ssl_context is None:
            self._ssl_context = build_ssl_context()
        return self._ssl_context

    async def releases(self, source: UpdateSource) -> tuple[Release, ...]:
        problem = source.problem
        if problem:
            raise ReleaseFeedError(problem)
        return await asyncio.to_thread(self._fetch, source)

    def _fetch(self, source: UpdateSource) -> tuple[Release, ...]:
        require_http(source.releases_url)
        request = urllib.request.Request(  # noqa: S310 - require_http above
            source.releases_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/vnd.github+json",
            },
        )
        try:
            with urllib.request.urlopen(  # noqa: S310 - require_http above
                request, timeout=self._timeout, context=self._context()
            ) as response:
                raw = response.read(MAX_BYTES)
        except urllib.error.HTTPError as error:
            raise ReleaseFeedError(self._http_problem(error, source)) from error
        except urllib.error.URLError as error:
            raise ReleaseFeedError(
                f"could not reach {source.api_base} - {error.reason}"
            ) from error
        except (TimeoutError, OSError) as error:
            raise ReleaseFeedError(f"the request failed - {error}") from error

        try:
            document = json.loads(raw.decode("utf-8", errors="replace"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ReleaseFeedError(
                f"{source.api_base} did not answer with JSON - {error}"
            ) from error

        if not isinstance(document, list):
            raise ReleaseFeedError(
                "expected a list of releases; check that api_base is the API root"
            )
        return tuple(self._release(entry, source) for entry in document if isinstance(entry, dict))

    @staticmethod
    def _http_problem(error: urllib.error.HTTPError, source: UpdateSource) -> str:
        if error.code == 404:
            return (
                f"there is no repository called {source.repository} "
                "(or it is private to this token)"
            )
        if error.code in (403, 429):
            remaining = error.headers.get("X-RateLimit-Remaining") if error.headers else None
            if remaining == "0":
                return (
                    "GitHub is rate limiting this address - unauthenticated requests "
                    "are capped at 60 an hour. Try again later."
                )
            return f"{source.api_base} refused the request ({error.code})"
        return f"{source.api_base} answered {error.code} {error.reason}"

    @staticmethod
    def _release(entry: dict[str, Any], source: UpdateSource) -> Release:
        assets = entry.get("assets")
        assets = assets if isinstance(assets, list) else []
        chosen: dict[str, Any] = {}
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name", ""))
            if fnmatch.fnmatch(name.lower(), source.asset_pattern.lower()):
                chosen = asset
                break

        return Release(
            tag=str(entry.get("tag_name", "")),
            name=str(entry.get("name") or entry.get("tag_name") or ""),
            prerelease=entry.get("prerelease", False) is True,
            notes=str(entry.get("body") or ""),
            page_url=str(entry.get("html_url") or ""),
            asset_name=str(chosen.get("name", "")),
            asset_url=str(chosen.get("browser_download_url", "")),
            asset_size=int(chosen.get("size", 0) or 0),
        )


DOWNLOAD_CHUNK = 64 * 1024
"""Read and written a chunk at a time."""

DOWNLOAD_TIMEOUT_SECONDS = 60
"""Per read, not for the whole transfer. A slow connection is allowed to be slow; a."""

PARTIAL_SUFFIX = ".part"
"""What an unfinished download is called."""

class HttpAssetDownload(AssetDownloadPort):
    """`AssetDownloadPort` over `urllib`, in a thread, in chunks."""

    def __init__(
        self,
        timeout: int = DOWNLOAD_TIMEOUT_SECONDS,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._timeout = timeout
        self._ssl_context = ssl_context

    def _context(self) -> ssl.SSLContext:
        if self._ssl_context is None:
            self._ssl_context = build_ssl_context()
        return self._ssl_context

    async def fetch(self, url: str, target: Path) -> int:
        return await asyncio.to_thread(self._pull, url, target)

    def _pull(self, url: str, target: Path) -> int:
        require_http(url)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 - require_http above
        staging = target.with_suffix(target.suffix + PARTIAL_SUFFIX)
        total = 0
        with urllib.request.urlopen(  # noqa: S310 - require_http above
            request, timeout=self._timeout, context=self._context()
        ) as response:
            with staging.open("wb") as handle:
                while True:
                    chunk = response.read(DOWNLOAD_CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    total += len(chunk)
        staging.replace(target)
        return total
