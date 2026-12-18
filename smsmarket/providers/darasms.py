
"""
DaraSMS provider - SMS-Activate compatible API.

Allowed API actions:
  - getNumber      (purchase number)
  - getStatus      (poll SMS)
  - setStatus      (cancel / mark done)
  - getPrices      (bulk price sync)

Prices for users are served from the local database (Pricing model).
No live price or balance requests during normal site usage.
"""

import json
import logging

import requests
from decouple import config
from requests.exceptions import ConnectionError, Timeout

logger = logging.getLogger(__name__)

BASE_URL = config(
    "DARASMS_BASE_URL",
    default="https://darasms.com/stubs/handler_api.php",
)

API_KEY = config("DARASMS_API_KEY", default="")

MAX_PRICE = config(
    "DARASMS_MAX_PRICE",
    default=50,
    cast=float,
)

COUNTRY_USA = 187

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Referer": "https://darasms.com/",
}

ERRORS = {
    "BAD_KEY": "Invalid DaraSMS API key",
    "WRONG_API_KEY": "Invalid DaraSMS API key",
    "NO_NUMBERS": "No numbers available for this service right now",
    "NO_MONEY": "Insufficient DaraSMS balance - top up your account",
    "MAX_PRICE_EXCEEDED": "Current price is above the allowed max_price",
    "TOO_MANY_ACTIVE_RENTALS": (
        "Account limit reached. "
        "Finish or cancel existing orders first"
    ),
    "NO_ACTIVATION": "Order/rental not found",
    "ACCESS_READY": "Rental already completed",
}

NON_RETRYABLE = {
    "BAD_KEY",
    "WRONG_API_KEY",
    "NO_MONEY",
    "TOO_MANY_ACTIVE_RENTALS",
}


class DaraSMSError(Exception):
    """Raised when DaraSMS returns an API or business-logic error."""

    def __init__(self, message, raw="", retryable=False):
        super().__init__(message)
        self.raw = raw
        self.retryable = retryable


def _friendly_error(raw):
    return ERRORS.get(raw.strip(), raw.strip())


def _is_cloudflare_challenge(text):
    """Detect Cloudflare challenge pages."""

    return (
        "<title>Just a moment" in text
        or "challenges.cloudflare.com" in text
        or "cf-mitigated" in text.lower()
    )


def _normalize_country(country):
    """Convert the application's country code to DaraSMS country ID."""

    if country is None:
        return COUNTRY_USA

    country = str(country).strip().upper()

    if country in ("US", "USA", "187"):
        return COUNTRY_USA

    raise DaraSMSError(
        f"DaraSMS does not support country {country}. "
        "Only the United States is supported."
    )


class DaraSmsProvider:
    """DaraSMS provider compatible with the existing SMS marketplace."""

    name = "darasms"

    def __init__(self, api_key=None, proxy=None):
        self.api_key = api_key or API_KEY

        self._session = requests.Session()
        self._session.headers.update(BROWSER_HEADERS)

        if proxy:
            self._session.proxies = {
                "http": proxy,
                "https": proxy,
            }

    # ------------------------------------------------------------------
    # LOW LEVEL REQUEST
    # ------------------------------------------------------------------

    def _request(self, params):
        """Send one request to DaraSMS without automatic retries."""

        if not self.api_key:
            raise DaraSMSError(
                "DaraSMS API key is not configured."
            )

        params = dict(params)
        params["api_key"] = self.api_key

        try:
            response = self._session.get(
                BASE_URL,
                params=params,
                timeout=30,
            )

        except (ConnectionError, Timeout) as exc:
            raise DaraSMSError(
                f"Could not reach DaraSMS ({type(exc).__name__}).",
                retryable=True,
            ) from exc

        logger.info(
            "DaraSMS %s: status=%s body=%s",
            params.get("action"),
            response.status_code,
            response.text[:500],
        )

        body = response.text.strip()

        if response.status_code == 401 or body in (
            "BAD_KEY",
            "WRONG_API_KEY",
        ):
            raise PermissionError(
                "DaraSMS rejected the API key. Check your API key."
            )

        if body in NON_RETRYABLE:
            raise DaraSMSError(
                f"DaraSMS error: {_friendly_error(body)}",
                raw=body,
            )

        if response.status_code == 403:
            if _is_cloudflare_challenge(response.text):
                raise DaraSMSError(
                    "DaraSMS blocked the request through Cloudflare (403). "
                    "Contact DaraSMS support if your server IP needs "
                    "whitelisting."
                )

            raise DaraSMSError(
                f"403 Forbidden from DaraSMS: {response.text[:200]}"
            )

        try:
            response.raise_for_status()

        except requests.exceptions.HTTPError as exc:
            raise DaraSMSError(
                f"DaraSMS HTTP error: {exc}"
            ) from exc

        return response

    # ------------------------------------------------------------------
    # COUNTRY AND SERVICE CATALOG
    # ------------------------------------------------------------------

    def get_countries(self):
        """DaraSMS supports USA only."""

        return [
            {
                "ID": str(COUNTRY_USA),
                "name": "United States",
                "short_name": "US",
            }
        ]

    def get_all_prices(self, country=COUNTRY_USA):
        """
        Bulk price synchronization.

        Returns:
        {
            "service_code": {
                "cost": float,
                "count": int
            }
        }
        """

        country = _normalize_country(country)

        response = self._request({
            "action": "getPrices",
            "country": country,
        })

        try:
            data = json.loads(response.text)

        except json.JSONDecodeError as exc:
            raise DaraSMSError(
                "DaraSMS returned invalid JSON for getPrices."
            ) from exc

        if not isinstance(data, dict):
            return {}

        sample = next(iter(data.values()), None)

        # Shape A: {service: {cost, count}}
        if isinstance(sample, dict) and (
            "cost" in sample or "count" in sample
        ):
            return data

        # Shape B: {country: {service: {cost, count}}}
        inner = (
            data.get(str(country))
            or data.get(country)
            or {}
        )

        return inner if isinstance(inner, dict) else {}

    def get_services(self, country=None):
        """Return the services available through the bulk price catalog."""

        prices = self.get_all_prices(
            country or COUNTRY_USA
        )

        return [
            {
                "ID": code,
                "name": str(code).upper(),
            }
            for code in prices
        ]

    def service_display_name(self, code):
        names = {
            "wa": "WhatsApp",
            "tg": "Telegram",
            "ig": "Instagram",
            "fb": "Facebook",
            "go": "Google/Gmail",
            "tw": "Twitter / X",
            "lf": "TikTok",
            "ds": "Discord",
            "am": "Amazon",
            "nf": "Netflix",
            "pm": "ProtonMail",
            "nv": "Naver",
            "ka": "KakaoTalk",
            "ok": "OK.ru",
            "vk": "VK",
            "vb": "Viber",
            "sn": "Snapchat",
            "dr": "DoorDash",
            "ub": "Uber",
            "ly": "Lyft",
            "ai": "Airbnb",
            "np": "PayPal",
            "ym": "Yahoo",
            "ms": "Microsoft",
            "bl": "Blizzard",
            "dc": "Dating sites",
        }

        return names.get(code, str(code).upper())

    def get_price(self, service_code, country_code=None):
        """
        Compatibility with the existing services.py interface.

        Uses the bulk getPrices catalog rather than a separate live
        price endpoint.
        """

        country = _normalize_country(country_code)
        prices = self.get_all_prices(country)

        info = prices.get(service_code)

        if not isinstance(info, dict):
            raise DaraSMSError(
                "Service price is not available."
            )

        try:
            price = float(info.get("cost", info.get("price", 0)) or 0)
            count = int(info.get("count", info.get("available", 0)) or 0)

        except (TypeError, ValueError):
            raise DaraSMSError(
                "Invalid service price information."
            )

        if price <= 0 or count <= 0:
            raise DaraSMSError(
                "No numbers are currently available."
            )

        return {
            "price_usd": price,
            "available": count,
        }

    # ------------------------------------------------------------------
    # PURCHASE
    # ------------------------------------------------------------------

    def purchase(
        self,
        service_code,
        country_code=None,
        max_price=None,
        areas=None,
        carriers=None,
    ):
        """Purchase a USA number."""

        country = _normalize_country(country_code)

        params = {
            "action": "getNumber",
            "service": service_code,
            "country": country,
            "max_price": (
                MAX_PRICE if max_price is None else max_price
            ),
        }

        if areas:
            params["areas"] = areas

        if carriers:
            params["carriers"] = carriers

        response = self._request(params)
        result = response.text.strip()

        if result.startswith("ACCESS_NUMBER:"):
            parts = result.split(":", 2)

            if len(parts) != 3:
                raise DaraSMSError(
                    f"Invalid DaraSMS purchase response: {result}"
                )

            _, order_id, phone = parts

            price = response.headers.get("X-Price")

            try:
                actual_price = float(price) if price else None

            except (TypeError, ValueError):
                logger.warning(
                    "Invalid DaraSMS X-Price header: %s",
                    price,
                )
                actual_price = None

            return {
                "order_id": order_id,
                "phone_number": phone,
                "status": "waiting",
                "price_usd": actual_price,
            }

        raise DaraSMSError(
            f"DaraSMS purchase failed: {_friendly_error(result)}",
            raw=result,
            retryable=result not in NON_RETRYABLE,
        )

    # ------------------------------------------------------------------
    # SMS POLLING
    # ------------------------------------------------------------------

    def check_sms(self, order_id, full_text=True):
        """Poll an activation for its SMS verification code."""

        params = {
            "action": "getStatus",
            "id": order_id,
        }

        if full_text:
            params["text"] = 1

        response = self._request(params)
        result = response.text.strip()

        if result.startswith("STATUS_OK:"):
            sms_code = result.split(":", 1)[1].strip()

            return {
                "status": "ok",
                "sms": sms_code,
                "full_sms": (
                    response.headers.get("X-Text") or sms_code
                ),
            }

        if result in (
            "STATUS_WAIT_CODE",
            "STATUS_WAIT",
        ):
            return {"status": "waiting"}

        if result == "STATUS_CANCEL":
            return {"status": "cancelled"}

        if result == "NO_ACTIVATION":
            return {
                "status": "not_found",
                "message": "Invalid order ID",
            }

        return {"status": "waiting"}

    # ------------------------------------------------------------------
    # CANCELLATION
    # ------------------------------------------------------------------

    def cancel_order(self, order_id):
        """Cancel an activation."""

        result = self._request({
            "action": "setStatus",
            "id": order_id,
            "status": 8,
        }).text.strip()

        if result == "ACCESS_CANCEL":
            return {"success": True}

        return {
            "success": False,
            "error": _friendly_error(result),
        }

    def cancel(self, order_id):
        """Compatibility with existing views and background jobs."""

        result = self.cancel_order(order_id)
        return result.get("success", False)

    # ------------------------------------------------------------------
    # COMPLETION
    # ------------------------------------------------------------------

    def mark_done(self, order_id):
        """Mark an activation as completed."""

        result = self._request({
            "action": "setStatus",
            "id": order_id,
            "status": 6,
        }).text.strip()

        return result == "ACCESS_ACTIVATION"

    def finish(self, order_id):
        """Compatibility with the existing services.py interface."""

        return self.mark_done(order_id)
