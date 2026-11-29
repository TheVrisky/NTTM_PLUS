# -*- coding: utf-8 -*-
"""
Phase 3B: GitHub Actions quota monitoring & smart error translation.

Two responsibilities:

1. ``translate_github_error`` — turns raw GitHub API failure responses
   (``HTTP 403: {...}``) into actionable, Persian-language messages that
   distinguish rate limits (with reset time), Actions billing exhaustion,
   bad tokens and missing repository access.

2. ``ActionsQuotaMonitor`` — a thread-safe, cached monitor that gathers:
   - Actions billing minutes (best-effort; needs a token with the ``user``
     scope, degrades gracefully to ``None``),
   - API rate-limit budget (``GET /rate_limit``),
   - Daemon worker state (runs today + elapsed/remaining of the live run
     against the 5.5-hour continuous cap).

All network calls are fail-safe: the UI must never crash because the
quota monitor could not reach GitHub.
"""

import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import requests

logger = logging.getLogger("GHQuota")

# daemon.yml runs with max_hours=5.5 → 330 minutes of continuous runtime
DAEMON_MAX_MINUTES = 330

# Messages are shown verbatim in the UI toast/status areas.
_MSG_TOKEN_INVALID = (
    "توکن گیت‌هاب نامعتبر یا منقضی شده است (HTTP 401). "
    "یک PAT تازه با دسترسی repo بسازید و در تنظیمات وارد کنید."
)
_MSG_FORBIDDEN = (
    "گیت‌هاب اجازه این عملیات را نداد (HTTP 403). "
    "احتمالاً توکن شما scope کافی ندارد یا مخزن خصوصی است و توکن به آن دسترسی ندارد."
)
_MSG_NOT_FOUND = (
    "مخزن یا مسیر مورد نظر در گیت‌هاب پیدا نشد (HTTP 404). "
    "نام مخزن را بررسی کنید و مطمئن شوید توکن به مخزن خصوصی دسترسی دارد (scope: repo)."
)
_MSG_VALIDATION = (
    "درخواست توسط گیت‌هاب رد شد (HTTP 422). "
    "معمولاً یعنی workflow غیرفعال است یا شاخه انتخاب‌شده در مخزن وجود ندارد."
)
_MSG_SERVER = "گیت‌هاب موقتاً با مشکل مواجه شده است (HTTP {code}). چند لحظه بعد دوباره تلاش کنید."
_MSG_NETWORK = "ارتباط با گیت‌هاب برقرار نشد. اتصال اینترنت یا فیلترشکن را بررسی کنید."
_MSG_RATE_LIMIT = (
    "سهمیه درخواست API گیت‌هاب تمام شده است (محدودیت ساعتانه). "
    "حدود {time} به وقت شما ریست می‌شود ({mins} دقیقه دیگر)."
)
_MSG_SECONDARY_LIMIT = (
    "گیت‌هاب درخواست‌ها را موقتاً کند کرده است (secondary rate limit). "
    "لطفاً {secs} ثانیه دیگر دوباره تلاش کنید."
)
_MSG_ACTIONS_BILLING = (
    "سهمیه دقایق Actions حساب گیت‌هاب به پایان رسیده است. "
    "برای مخازن خصوصی باید Billing/Spending limit حساب را افزایش دهید یا "
    "صبر کنید تا سهمیه ماهانه ریست شود (مخازن عمومی محدودیت دقایق ندارند)."
)


def _fmt_local_time(epoch_seconds: float) -> str:
    """Epoch seconds → 'HH:MM' in the machine's local time."""
    try:
        dt = datetime.fromtimestamp(float(epoch_seconds))
        return dt.strftime("%H:%M")
    except Exception:
        return "چند دقیقه"


def _extract_json_message(text: str) -> str:
    """Pulls `message` out of a GitHub JSON error body, if present."""
    try:
        data = json.loads(text or "{}")
        msg = data.get("message", "")
        return str(msg) if msg else ""
    except Exception:
        return ""


def translate_github_error(
    status_code: int,
    response_text: str = "",
    headers: Optional[Dict[str, str]] = None,
    context: str = "",
) -> str:
    """
    Converts a GitHub API HTTP failure into a Persian, user-facing message.

    ``context`` is an optional short label like "آپلود پاکت" that gets
    prefixed so the user knows which step failed.
    """
    headers = headers or {}
    body_msg = _extract_json_message(response_text)
    lowered = (body_msg or response_text or "").lower()
    prefix = f"خطا در {context}: " if context else ""

    # ---- 403 family: three very different causes ------------------------
    if status_code in (403, 429):
        # Primary API rate limit → header-driven, most precise signal
        try:
            remaining = int(float(headers.get("X-RateLimit-Remaining", "1")))
        except (TypeError, ValueError):
            remaining = 1
        if remaining <= 0:
            reset_raw = headers.get("X-RateLimit-Reset", "0")
            try:
                reset_epoch = float(reset_raw)
                mins = max(1, int((reset_epoch - time.time()) / 60) + 1)
            except (TypeError, ValueError):
                reset_epoch, mins = 0, 60
            when = _fmt_local_time(reset_epoch) if reset_epoch else "نامشخص"
            return prefix + _MSG_RATE_LIMIT.format(time=when, mins=mins)

        # Secondary rate limit → Retry-After or the classic abuse message
        retry_after = headers.get("Retry-After")
        if retry_after:
            try:
                secs = max(5, int(float(retry_after)))
            except (TypeError, ValueError):
                secs = 60
            return prefix + _MSG_SECONDARY_LIMIT.format(secs=secs)
        if "secondary" in lowered or "abuse" in lowered:
            return prefix + _MSG_SECONDARY_LIMIT.format(secs=60)

        # Actions minutes exhausted on private repos (billing messages)
        billing_markers = (
            "payment required",
            "spending limit",
            "billing",
            "usage-based",
            "has exceeded",
            "minutes used",
        )
        if any(marker in lowered for marker in billing_markers):
            return prefix + _MSG_ACTIONS_BILLING

        return prefix + _MSG_FORBIDDEN

    # ---- remaining status codes -----------------------------------------
    if status_code == 401:
        return prefix + _MSG_TOKEN_INVALID
    if status_code == 404:
        return prefix + _MSG_NOT_FOUND
    if status_code == 422:
        return prefix + _MSG_VALIDATION
    if status_code >= 500:
        return prefix + _MSG_SERVER.format(code=status_code)
    if status_code == 0:
        return prefix + _MSG_NETWORK

    detail = body_msg or (response_text or "")[:180]
    return prefix + f"خطای HTTP {status_code} از گیت‌هاب. {detail}".strip()


class ActionsQuotaMonitor:
    """
    Thread-safe, cached monitor for GitHub Actions usage and limits.

    One instance per app; ``get_status()`` returns a plain dict that the
    UI bridge serializes directly. Cached for ``cache_ttl`` seconds so the
    UI can poll every minute without hammering the API.
    """

    def __init__(self, config, cache_ttl: float = 60.0):
        self._config = config
        self._cache_ttl = max(15.0, float(cache_ttl))
        self._lock = threading.Lock()
        self._cached: Optional[Dict[str, Any]] = None
        self._cached_at: float = 0.0
        # One-shot low-quota warning flag (reset when quota recovers)
        self._warned_low = False

    # ---------------- helpers ----------------

    def _api(self, method: str, url: str, timeout: int = 12) -> Tuple[int, Any, Dict[str, str]]:
        """Minimal API call returning (status, parsed-or-None, headers)."""
        headers = {"Accept": "application/vnd.github+json"}
        token = (getattr(self._config, "github_token", "") or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            resp = requests.request(method, url, headers=headers, timeout=timeout)
            data = None
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    data = None
            return resp.status_code, data, dict(resp.headers)
        except Exception as e:
            logger.debug(f"Quota monitor API error ({url}): {e}")
            return 0, None, {}

    def _fetch_billing(self, owner: str) -> Optional[Dict[str, Any]]:
        """
        Best-effort Actions minutes lookup. Requires a classic PAT with the
        ``user`` scope; returns None when the token lacks it (common case).
        """
        url = f"https://api.github.com/users/{owner}/settings/billing/actions"
        status, data, _ = self._api("GET", url)
        if status != 200 or not data:
            return None
        try:
            used = int(data.get("total_minutes_used", 0))
            included = int(data.get("included_minutes", 0) or 0)
            left = max(0, included - used) if included else None
            pct = round(used * 100.0 / included, 1) if included else None
            return {
                "minutes_used": used,
                "minutes_included": included,
                "minutes_left": left,
                "used_pct": pct,
            }
        except Exception:
            return None

    def _fetch_api_rate(self) -> Dict[str, Any]:
        status, data, headers = self._api("GET", "https://api.github.com/rate_limit")
        if status != 200 or not data:
            return {"available": False}
        try:
            core = data.get("resources", {}).get("core", {})
            remaining = int(core.get("remaining", 0))
            limit = int(core.get("limit", 0))
            reset_epoch = int(core.get("reset", 0))
            return {
                "available": True,
                "remaining": remaining,
                "limit": limit,
                "reset_in_min": max(0, int((reset_epoch - time.time()) / 60) + 1),
            }
        except Exception:
            return {"available": False}

    def _fetch_daemon_state(self, owner: str, repo: str) -> Dict[str, Any]:
        base = f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/daemon.yml/runs"
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        state: Dict[str, Any] = {
            "active": False,
            "elapsed_min": None,
            "remaining_min": None,
            "max_min": DAEMON_MAX_MINUTES,
            "runs_today": 0,
        }

        # Count today's runs (includes finished ones)
        status, data, _ = self._api(
            "GET", f"{base}?created=>={today}&per_page=100", timeout=12
        )
        if status == 200 and data:
            state["runs_today"] = int(data.get("total_count", 0))

        # Live run → elapsed vs the 5.5h continuous cap
        status, data, _ = self._api(
            "GET", f"{base}?status=in_progress&per_page=5", timeout=12
        )
        if status == 200 and data and data.get("total_count", 0) > 0:
            run = (data.get("workflow_runs") or [None])[0]
            if run:
                state["active"] = True
                started_raw = run.get("started_at")
                if started_raw:
                    try:
                        started = datetime.fromisoformat(
                            started_raw.replace("Z", "+00:00")
                        )
                        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
                        state["elapsed_min"] = int(elapsed // 60)
                        state["remaining_min"] = max(
                            0, DAEMON_MAX_MINUTES - int(elapsed // 60)
                        )
                    except Exception:
                        pass
        return state

    # ---------------- public API ----------------

    def refresh(self) -> Dict[str, Any]:
        """Forces a fresh collection (ignores the cache)."""
        repo = (getattr(self._config, "github_repo", "") or "").strip()
        result: Dict[str, Any] = {
            "supported": bool(repo and "/" in repo),
            "billing": None,
            "api_rate": {"available": False},
            "daemon": {
                "active": False,
                "elapsed_min": None,
                "remaining_min": None,
                "max_min": DAEMON_MAX_MINUTES,
                "runs_today": 0,
            },
            "low_warning": False,
        }
        if not result["supported"]:
            return result

        owner = repo.split("/", 1)[0]
        owner_repo = repo
        result["billing"] = self._fetch_billing(owner)
        result["api_rate"] = self._fetch_api_rate()
        result["daemon"] = self._fetch_daemon_state(owner, owner_repo)

        # One-shot low-quota warning (only when billing data is available)
        billing = result["billing"]
        if billing and billing.get("minutes_left") is not None:
            included = billing.get("minutes_included") or 0
            left = billing.get("minutes_left") or 0
            if included and left <= included * 0.1:
                result["low_warning"] = not self._warned_low
                self._warned_low = True
            elif left > included * 0.15:
                self._warned_low = False  # allow re-warning next cycle

        with self._lock:
            self._cached = result
            self._cached_at = time.time()
        return result

    def get_status(self, force: bool = False) -> Dict[str, Any]:
        """Returns the cached status, refreshing when stale."""
        with self._lock:
            fresh = (
                self._cached is not None
                and (time.time() - self._cached_at) < self._cache_ttl
            )
        if fresh and not force:
            return self._cached or {}
        return self.refresh()
