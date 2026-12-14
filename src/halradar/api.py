"""Thin client for the İBB "Hal Ürünleri ve Fiyatları" web service.

Dataset page: https://data.ibb.gov.tr/dataset/hal-urunleri-ve-fiyatlari-web-servisi
The Swagger spec on the host does not load, so the endpoints below were
confirmed by calling them directly.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any

import requests

BASE_URL = "https://halfiyatlaripublicdata.ibb.gov.tr/api/HalManager"
USER_AGENT = "hal-fiyat-radar/0.1 (open-data research client)"


class HalApiError(RuntimeError):
    pass


class HalApi:
    def __init__(
        self,
        base_url: str = BASE_URL,
        timeout: float = 90.0,
        retries: int = 4,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

    def _call(self, endpoint: str, body: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        url = f"{self.base_url}/{endpoint}"
        last_exc: Exception | None = None
        for attempt in range(self.retries):
            try:
                if body is None:
                    resp = self.session.get(url, timeout=self.timeout)
                else:
                    resp = self.session.post(url, json=body, timeout=self.timeout)
                resp.raise_for_status()
                payload = resp.json()
                if payload.get("ResponseStatus") is False:
                    raise HalApiError(f"{endpoint}: {payload.get('Message')}")
                return payload.get("Results") or []
            except (requests.RequestException, ValueError) as exc:
                last_exc = exc
                time.sleep(2**attempt)
        raise HalApiError(f"{endpoint} failed after {self.retries} attempts: {last_exc}")

    def markets(self) -> list[dict[str, Any]]:
        return self._call("getMarkets")

    def categories(self) -> list[dict[str, Any]]:
        return self._call("getCategories")

    def measure_types(self) -> list[dict[str, Any]]:
        return self._call("getMeasureTypes")

    def product_types(self) -> list[dict[str, Any]]:
        return self._call("getProductTypes")

    def prices_by_day(self, day: date) -> list[dict[str, Any]]:
        return self._call("getProductPricebyDay", {"item": {"Day": day.isoformat()}})

    def prices_by_product(self, product_id: str) -> list[dict[str, Any]]:
        return self._call("getProductPricebyProductId", {"item": {"TabelaGId": product_id}})
