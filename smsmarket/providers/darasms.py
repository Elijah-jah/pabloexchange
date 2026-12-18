
"""
DaraSMS provider — USA only.
SMS-Activate-compatible API.

API documentation:
https://darasms.com/stubs/handler_api.php
"""

import logging

import requests
from decouple import config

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

USA_COUNTRY_CODE = "187"


SERVICE_NAMES = {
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


class DaraSmsProvider:
    name = "darasms"

    def _get(self, **params):
        if not API_KEY:
            raise Exception("DaraSMS API key is not configured.")

        params["api_key"] = API_KEY

        response = requests.get(
            BASE_URL,
            params=params,
            timeout=30,
        )

        response.raise_for_status()
        return response

    # ---------------- CATALOG ----------------

    def get_countries(self):
        """DaraSMS supports USA only."""

        return [
            {
                "ID": USA_COUNTRY_CODE,
                "name": "United States",
                "short_name": "US",
            }
        ]

    @staticmethod
    def _normalize_entry(info):
        """Normalize flat and country-nested price responses."""

        if not isinstance(info, dict):
            return {"price": 0.0, "count": 0}

        if "price" in info or "cost" in info:
            try:
                price = float(
                    info.get("price", info.get("cost")) or 0
                )
            except (TypeError, ValueError):
                price = 0.0

            try:
                count = int(
                    info.get("count", info.get("available")) or 0
                )
            except (TypeError, ValueError):
                count = 0

            return {
                "price": price,
                "count": count,
            }

        return {"price": 0.0, "count": 0}

    @staticmethod
    def _usa_entry(info):
        """Extract USA pricing from a service's price information."""

        if not isinstance(info, dict):
            return {"price": 0.0, "count": 0}

        if "price" in info or "cost" in info:
            return DaraSmsProvider._normalize_entry(info)

        usa_info = info.get(USA_COUNTRY_CODE)

        if isinstance(usa_info, dict):
            return DaraSmsProvider._normalize_entry(usa_info)

        return {"price": 0.0, "count": 0}

    def get_all_prices(self):
        """Fetch all service prices and USA availability."""

        response = self._get(action="getPricesVerification")
        data = response.json()

        if not isinstance(data, dict):
            raise Exception("Invalid DaraSMS price response.")

        return {
            code: self._usa_entry(info)
            for code, info in data.items()
        }

    def get_services(self, country=None):
        """Return services available in the USA."""

        prices = self.get_all_prices()

        return [
            {
                "ID": code,
                "name": self.service_display_name(code),
            }
            for code, info in prices.items()
            if info["price"] > 0 and info["count"] > 0
        ]

    def service_display_name(self, code):
        return SERVICE_NAMES.get(code, code.upper())

    def get_price(self, service_code, country_code=None):
        """Get the selected service's USA price."""

        if country_code and str(country_code) != USA_COUNTRY_CODE:
            raise Exception("DaraSMS only supports the United States.")

        data = self.get_all_prices()
        entry = data.get(service_code)

        if not entry:
            raise Exception("Service is not available.")

        if entry["price"] <= 0 or entry["count"] <= 0:
            raise Exception("No numbers are currently available.")

        return {
            "price_usd": entry["price"],
            "available": entry["count"],
        }

    # ---------------- BALANCE ----------------

    def get_balance(self):
        response = self._get(action="getBalance")
        text = response.text.strip()

        if text.startswith("ACCESS_BALANCE:"):
            try:
                return float(text.split(":", 1)[1])
            except (TypeError, ValueError):
                raise Exception("Invalid DaraSMS balance response.")

        raise Exception(text)

    # ---------------- ORDERS ----------------

    def purchase(self, service_code, country_code=None):
        """Purchase a USA number."""

        if country_code and str(country_code) != USA_COUNTRY_CODE:
            raise Exception("DaraSMS only supports the United States.")

        response = self._get(
            action="getNumber",
            service=service_code,
            max_price=MAX_PRICE,
        )

        text = response.text.strip()

        if text.startswith("ACCESS_NUMBER:"):
            parts = text.split(":", 2)

            if len(parts) != 3:
                raise Exception("Invalid DaraSMS number response.")

            _, order_id, phone = parts

            result = {
                "phone_number": phone,
                "order_id": order_id,
            }

            actual_price = response.headers.get("X-Price")

            if actual_price:
                try:
                    result["price_usd"] = float(actual_price)
                except (TypeError, ValueError):
                    logger.warning(
                        "Invalid DaraSMS X-Price header: %s",
                        actual_price,
                    )

            return result

        raise Exception(text)

    def check_sms(self, order_id):
        """Check an activation for an incoming SMS."""

        response = self._get(
            action="getStatus",
            id=order_id,
            text=1,
        )

        text = response.text.strip()

        if text.startswith("STATUS_OK:"):
            sms_code = text.split(":", 1)[1].strip()

            full_sms = (
                response.headers.get("X-Text")
                or sms_code
            )

            return {
                "status": "ok",
                "sms": sms_code,
                "full_sms": full_sms,
            }

        if text == "STATUS_WAIT_CODE" or text.startswith("STATUS_WAIT"):
            return {"status": "waiting"}

        if text == "STATUS_CANCEL":
            return {"status": "cancelled"}

        if text == "NO_ACTIVATION":
            return {"status": "not_found"}

        raise Exception(text)

    def cancel(self, order_id):
        """Cancel an activation."""

        response = self._get(
            action="setStatus",
            id=order_id,
            status=8,
        )

        return response.text.strip() == "ACCESS_CANCEL"

    def finish(self, order_id):
        """Mark a successfully received activation as completed."""

        response = self._get(
            action="setStatus",
            id=order_id,
            status=6,
        )

        return response.text.strip() == "ACCESS_ACTIVATION"
