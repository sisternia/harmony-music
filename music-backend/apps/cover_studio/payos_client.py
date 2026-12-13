"""Official PayOS Merchant API v2 client & HMAC-SHA256 signature helper.

Supports:
- Creating dynamic VietQR payment links (`POST /v2/payment-requests`)
- Querying live payment status (`GET /v2/payment-requests/{orderCode}`) — enables
  automatic settlement even on localhost before a public webhook tunnel is set up
- Cancelling pending payment links (`POST /v2/payment-requests/{orderCode}/cancel`)
- Verifying PayOS webhook payloads with sorted-key HMAC-SHA256 (`PAYOS_CHECKSUM_KEY`)
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

from fastapi import HTTPException
import httpx

from .auth_guard import _load_backend_dotenv_value

log = logging.getLogger(__name__)

PAYOS_DEFAULT_API_BASE = "https://api-merchant.payos.vn"

# Common Napas BIN -> readable bank name for VietQR checkout display
NAPAS_BIN_NAMES: dict[str, str] = {
    "970422": "MBBank",
    "970416": "ACB",
    "970418": "BIDV",
    "970415": "VietinBank",
    "970436": "Vietcombank",
    "970407": "Techcombank",
    "970423": "TPBank",
    "970432": "VPBank",
    "970441": "VIB",
    "970452": "KienlongBank",
    "546034": "Cake by VPBank",
    "546035": "Ubank by VPBank",
    "970448": "OCB",
    "970403": "Sacombank",
    "970437": "HDBank",
    "970426": "MSB",
    "970405": "Agribank",
    "970443": "SHB",
    "970431": "Eximbank",
    "970428": "Nam A Bank",
    "970454": "BVBank",
}


def read_billing_env(key: str, default: str = "") -> str:
    """Read billing setting from process env first (honoring explicit empty override in tests),
    then fall back to `music-backend/.env` for local non-Docker development.
    """
    if key in os.environ:
        return os.environ[key].strip()
    dotenv_val = _load_backend_dotenv_value(key)
    if dotenv_val is not None and dotenv_val.strip() != "":
        return dotenv_val.strip()
    return default


@dataclass(frozen=True)
class PayOSConfig:
    client_id: str
    api_key: str
    checksum_key: str
    return_url: str
    cancel_url: str
    api_base: str = PAYOS_DEFAULT_API_BASE

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.api_key and self.checksum_key)


def get_payos_config() -> PayOSConfig:
    return PayOSConfig(
        client_id=read_billing_env("PAYOS_CLIENT_ID"),
        api_key=read_billing_env("PAYOS_API_KEY"),
        checksum_key=read_billing_env("PAYOS_CHECKSUM_KEY"),
        return_url=read_billing_env(
            "PAYOS_RETURN_URL",
            "http://localhost:8081/profile?tab=billing&payos=return",
        ),
        cancel_url=read_billing_env(
            "PAYOS_CANCEL_URL",
            "http://localhost:8081/profile?tab=billing&payos=cancel",
        ),
        api_base=read_billing_env("PAYOS_API_BASE", PAYOS_DEFAULT_API_BASE).rstrip("/"),
    )


def bin_to_bank_name(bin_code: str | None) -> str:
    code = str(bin_code or "").strip()
    if not code:
        return "PayOS VietQR"
    return NAPAS_BIN_NAMES.get(code, f"Ngân hàng ({code})")


def _normalize_payos_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (dict, list)):
        return json.dumps(_sort_nested(val), separators=(",", ":"), ensure_ascii=False)
    s = str(val)
    if s in ("null", "undefined"):
        return ""
    return s


def _sort_nested(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _sort_nested(obj[k]) for k in sorted(obj.keys())}
    if isinstance(obj, list):
        return [_sort_nested(item) for item in obj]
    return obj


def sign_payos_data(data: dict[str, Any], checksum_key: str) -> str:
    """Compute official PayOS sorted-key HMAC-SHA256 hex signature over a dict."""
    parts = [f"{k}={_normalize_payos_value(data[k])}" for k in sorted(data.keys())]
    canonical = "&".join(parts)
    return hmac.new(checksum_key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def sign_payos_payment_request(
    *,
    amount: int,
    cancel_url: str,
    description: str,
    order_code: int,
    return_url: str,
    checksum_key: str,
) -> str:
    """Compute official PayOS v2 `/v2/payment-requests` signature."""
    return sign_payos_data(
        {
            "amount": int(amount),
            "cancelUrl": cancel_url,
            "description": description,
            "orderCode": int(order_code),
            "returnUrl": return_url,
        },
        checksum_key,
    )


def verify_payos_webhook_payload(payload: dict[str, Any], checksum_key: str) -> bool:
    """Verify official PayOS webhook `signature` field against `data` using `PAYOS_CHECKSUM_KEY`."""
    if not checksum_key:
        return False
    sig = str(payload.get("signature") or "").strip().lower()
    data = payload.get("data")
    if not sig or not isinstance(data, dict):
        return False
    expected = sign_payos_data(data, checksum_key).lower()
    return hmac.compare_digest(sig, expected)


def _payos_headers(cfg: PayOSConfig) -> dict[str, str]:
    return {
        "x-client-id": cfg.client_id,
        "x-api-key": cfg.api_key,
        "Content-Type": "application/json",
    }


def create_payos_payment_link(
    cfg: PayOSConfig,
    *,
    payos_order_code: int,
    amount_vnd: int,
    description: str,
    item_title: str,
    buyer_email: str = "",
    expires_in_minutes: int = 30,
) -> dict[str, Any]:
    """Create a dynamic VietQR payment link on PayOS Merchant API v2."""
    if not cfg.configured:
        raise HTTPException(503, "PayOS chưa được cấu hình đủ PAYOS_CLIENT_ID / PAYOS_API_KEY / PAYOS_CHECKSUM_KEY.")

    clean_desc = description.strip()[:25]
    sig = sign_payos_payment_request(
        amount=int(amount_vnd),
        cancel_url=cfg.cancel_url,
        description=clean_desc,
        order_code=int(payos_order_code),
        return_url=cfg.return_url,
        checksum_key=cfg.checksum_key,
    )
    body: dict[str, Any] = {
        "orderCode": int(payos_order_code),
        "amount": int(amount_vnd),
        "description": clean_desc,
        "items": [{"name": item_title[:60], "quantity": 1, "price": int(amount_vnd)}],
        "returnUrl": cfg.return_url,
        "cancelUrl": cfg.cancel_url,
        "expiredAt": int(time.time()) + max(5, int(expires_in_minutes)) * 60,
        "signature": sig,
    }
    if buyer_email:
        body["buyerEmail"] = buyer_email

    url = f"{cfg.api_base}/v2/payment-requests"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers=_payos_headers(cfg), json=body)
    except httpx.HTTPError as exc:
        log.warning("PayOS create payment request network error: %s", exc)
        raise HTTPException(502, "Không thể kết nối tới cổng thanh toán PayOS. Vui lòng thử lại sau.") from exc

    try:
        payload = resp.json()
    except ValueError as exc:
        raise HTTPException(502, f"Phản hồi PayOS không hợp lệ (HTTP {resp.status_code}).") from exc

    code = str(payload.get("code") or "")
    data = payload.get("data")
    if resp.status_code >= 400 or code != "00" or not isinstance(data, dict):
        desc = payload.get("desc") or payload.get("message") or f"HTTP {resp.status_code}"
        log.warning("PayOS rejected payment request order=%s code=%s desc=%s", payos_order_code, code, desc)
        raise HTTPException(502, f"PayOS không thể tạo mã thanh toán ({code or resp.status_code}): {desc}")

    return data


def get_payos_payment_link(cfg: PayOSConfig, payos_order_code: int) -> dict[str, Any] | None:
    """Fetch live payment link status from PayOS API v2 (returns `data` dict or None on transient failure)."""
    if not cfg.configured:
        return None
    url = f"{cfg.api_base}/v2/payment-requests/{int(payos_order_code)}"
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url, headers=_payos_headers(cfg))
        payload = resp.json()
        if resp.status_code == 200 and str(payload.get("code") or "") == "00" and isinstance(payload.get("data"), dict):
            return payload["data"]
        log.warning(
            "PayOS get payment status non-ok order=%s status=%s code=%s desc=%s",
            payos_order_code,
            resp.status_code,
            payload.get("code"),
            payload.get("desc"),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("PayOS get payment status failed for order=%s: %s", payos_order_code, exc)
    return None


def cancel_payos_payment_link(
    cfg: PayOSConfig,
    payos_order_code: int,
    reason: str = "Khách hàng hủy đơn thanh toán",
) -> dict[str, Any] | None:
    """Best-effort cancel of a pending PayOS payment link."""
    if not cfg.configured:
        return None
    url = f"{cfg.api_base}/v2/payment-requests/{int(payos_order_code)}/cancel"
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=_payos_headers(cfg), json={"cancellationReason": reason[:120]})
        payload = resp.json()
        if resp.status_code == 200 and str(payload.get("code") or "") == "00" and isinstance(payload.get("data"), dict):
            return payload["data"]
    except Exception as exc:  # noqa: BLE001
        log.warning("PayOS cancel payment link failed for order=%s: %s", payos_order_code, exc)
    return None

