"""Branded HTML transactional email notifications for Harmony Auralis billing events.

Sends responsive, email-client-safe (Gmail / Apple Mail / Outlook) HTML + plain-text
multipart emails for every billing lifecycle transition:
  - `paid`         : Payment confirmed — itemized receipt, credit grant, active plan perks or
                     non-expiring credit pack notice.
  - `failed`       : Payment failed or underpaid — clear reason, shortfall details, retry & support guidance.
  - `cancelled`    : Order cancelled by user or payment gateway — confirmation & quick reorder CTA.
  - `expired`      : Pending VietQR / PayOS order expired — warning not to transfer to old QR & reorder CTA.
  - `plan_expired`     : Subscription period ended — auto-downgrade notice with 100% credit preservation guarantee.
  - `refund_requested` : User submitted a refund request — receipt confirmation & review timeline.
  - `refund_approved`  : Admin verified & refunded order — itemized refund receipt, bank ref & wallet/plan update.
  - `refund_rejected`  : Admin rejected refund request — clear explanation & reassurance that credits remain intact.

Uses the same `EMAIL_*` SMTP settings as Django Accounts (process env first, then
`music-backend/.env` fallback). Always dispatches asynchronously in a daemon thread by
default and never raises into webhook/API handlers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
import html
import logging
import smtplib
import threading
from typing import Any
from urllib.parse import urlsplit

from .payos_client import read_billing_env

log = logging.getLogger(__name__)

# Vietnam Standard Time (UTC+7) for human-readable invoice timestamps
_VN_TZ = timezone(timedelta(hours=7))

# Harmony Auralis brand palette (synced with music-frontend/src/styles/theme.css)
_C_BG = "#fbf9fb"
_C_SURFACE = "#ffffff"
_C_SURFACE_MUTED = "#f6f2f6"
_C_BORDER = "#e5dce7"
_C_BORDER_STRONG = "#cdbdd1"
_C_TEXT = "#352d3c"
_C_TEXT_MUTED = "#6f6277"
_C_PRIMARY = "#a04e55"
_C_PRIMARY_SOFT = "#f5e7eb"
_C_EBONY = "#28232f"
_C_OK = "#46715e"
_C_OK_SOFT = "#edf4ef"
_C_WARN = "#89612e"
_C_WARN_SOFT = "#faf2e6"
_C_DANGER = "#a0444e"
_C_DANGER_SOFT = "#fbecef"

_PROVIDER_LABELS: dict[str, str] = {
    "payos": "PayOS · Chuyển khoản VietQR 24/7",
    "sepay": "SePay · Chuyển khoản VietQR",
    "vietqr": "Chuyển khoản nhanh VietQR",
    "sandbox": "Chế độ kiểm thử Sandbox",
    "webhook": "Chuyển khoản ngân hàng tự động",
}

_PLAN_LABELS: dict[str, str] = {
    "free": "Miễn phí",
    "pro": "Pro Studio",
    "academy": "Học viện (Academy)",
}

_PLAN_PERKS_VI: dict[str, tuple[str, ...]] = {
    "pro": (
        "Ưu tiên hàng đợi xử lý cao khi tách nốt & tạo bản phối Piano",
        "Tạo cùng lúc tối đa 3 phiên bản Piano trong mỗi lượt",
        "Songscription tách lời & đồng bộ karaoke đa ngôn ngữ không giới hạn",
        "2 GB lưu trữ thư viện trực tuyến & chia sẻ liên kết không giới hạn",
    ),
    "academy": (
        "Ưu tiên hàng đợi xử lý cao nhất trên toàn hệ thống",
        "Tạo trọn bộ học liệu 4 trình độ & 4 bản nhạc đánh số ngón chỉ trong 1 chạm",
        "Tạo cùng lúc 3 phiên bản/lượt · Songscription & chia sẻ không giới hạn",
        "10 GB lưu trữ thư viện giảng dạy & quyền sử dụng cho lớp học / trung tâm",
    ),
}


@dataclass(frozen=True)
class SmtpConfig:
    backend: str
    host: str
    port: int
    username: str
    password: str
    use_tls: bool
    use_ssl: bool
    from_email: str
    app_base_url: str

    @property
    def mode(self) -> str:
        low = self.backend.lower().strip()
        if low in ("disabled", "none", "off", "false", "locmem", "dummy"):
            return "disabled"
        if "console" in low or "locmem" in low or "dummy" in low:
            return "console"
        if self.host:
            return "smtp"
        return "console"

    @property
    def configured(self) -> bool:
        return self.mode == "smtp"


def _derive_app_base_url() -> str:
    explicit = read_billing_env("APP_BASE_URL").rstrip("/")
    if explicit:
        return explicit
    ret = read_billing_env("PAYOS_RETURN_URL")
    if ret:
        parsed = urlsplit(ret)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
    return "http://localhost:8081"


def get_smtp_config() -> SmtpConfig:
    backend = read_billing_env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
    host = read_billing_env("EMAIL_HOST")
    raw_port = read_billing_env("EMAIL_PORT", "587")
    try:
        port = int(raw_port)
    except ValueError:
        port = 587
    username = read_billing_env("EMAIL_HOST_USER")
    password = read_billing_env("EMAIL_HOST_PASSWORD")
    use_tls = read_billing_env("EMAIL_USE_TLS", "True").lower() in ("1", "true", "yes", "on")
    use_ssl = read_billing_env("EMAIL_USE_SSL", "False").lower() in ("1", "true", "yes", "on") or port == 465
    from_email = read_billing_env("DEFAULT_FROM_EMAIL") or username or "no-reply@harmonyauralis.vn"
    return SmtpConfig(
        backend=backend,
        host=host,
        port=port,
        username=username,
        password=password,
        use_tls=use_tls and not use_ssl,
        use_ssl=use_ssl,
        from_email=from_email,
        app_base_url=_derive_app_base_url(),
    )


def get_billing_mailer_status() -> dict[str, Any]:
    """Safe non-secret mailer status for diagnostics."""
    cfg = get_smtp_config()
    return {
        "configured": cfg.configured,
        "mode": cfg.mode,
        "host": cfg.host or None,
        "port": cfg.port,
        "from_email": cfg.from_email,
        "app_base_url": cfg.app_base_url,
    }


def _fmt_vnd(amount: int | float | None) -> str:
    if amount is None:
        return "0đ"
    return f"{int(round(float(amount))):,}".replace(",", ".") + "đ"


def _fmt_credits(val: int | None) -> str:
    if val is None:
        return "0"
    return f"{int(val):,}".replace(",", ".")


def _fmt_dt_vn(iso_str: str | None) -> str:
    dt: datetime
    if iso_str:
        try:
            dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            dt = datetime.now(timezone.utc)
    else:
        dt = datetime.now(timezone.utc)
    return dt.astimezone(_VN_TZ).strftime("%d/%m/%Y · %H:%M (GMT+7)")


def _fmt_date_vn(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(_VN_TZ).strftime("%d/%m/%Y")
    except ValueError:
        return ""


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _format_from_header(from_email: str) -> str:
    name, addr = parseaddr(from_email)
    if not addr:
        return "Harmony Auralis <no-reply@harmonyauralis.vn>"
    return formataddr((name or "Harmony Auralis", addr))


def _greeting_name(email: str) -> str:
    local = email.split("@", 1)[0].strip() if "@" in email else ""
    return local or "bạn"


def _render_receipt_rows(rows: list[tuple[str, str, bool]]) -> str:
    """Render clean hairline key-value rows (label, html_value, is_mono)."""
    parts: list[str] = []
    total = len(rows)
    for idx, (label, val_html, is_mono) in enumerate(rows):
        border_css = f"border-bottom:1px solid {_C_BORDER};" if idx < total - 1 else ""
        font_css = (
            "font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px;"
            if is_mono
            else "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:13.5px;"
        )
        parts.append(
            f"""
            <tr>
              <td style="padding:11px 0;{border_css}color:{_C_TEXT_MUTED};font-size:13px;line-height:1.45;vertical-align:top;width:42%;">{_esc(label)}</td>
              <td style="padding:11px 0;{border_css}color:{_C_TEXT};{font_css}font-weight:600;line-height:1.45;text-align:right;vertical-align:top;word-break:break-word;">{val_html}</td>
            </tr>
            """
        )
    return "".join(parts)


def build_billing_email(
    event: str,
    *,
    to_email: str,
    order: dict[str, Any] | None = None,
    wallet: dict[str, Any] | None = None,
    refund: dict[str, Any] | None = None,
    reason: str = "",
    paid_amount_vnd: int | None = None,
    old_plan: str | None = None,
    app_base_url: str | None = None,
    support_email: str | None = None,
) -> tuple[str, str, str]:
    """Build `(subject, plain_text, html_body)` for any billing notification event."""
    cfg = get_smtp_config()
    base_url = (app_base_url or cfg.app_base_url).rstrip("/")
    billing_url = f"{base_url}/profile?tab=billing"
    support_addr = parseaddr(support_email or cfg.from_email)[1] or "support@harmonyauralis.vn"
    recipient_name = _greeting_name(to_email)

    ord_data = order or {}
    w_data = wallet or {}
    ref_data = refund or {}

    order_code = str(ord_data.get("order_code") or ref_data.get("order_code") or "")
    title = str(ord_data.get("title") or ref_data.get("order_title") or "Đơn thanh toán Harmony Auralis")
    item_kind = str(ord_data.get("item_kind") or ref_data.get("item_kind") or "pack")
    plan_grant = str(ord_data.get("plan_grant") or ref_data.get("plan_grant") or "")
    credits_grant = int(ord_data.get("credits_grant") or ref_data.get("credits_grant") or 0)
    amount_vnd = int(ord_data.get("amount_vnd") or ref_data.get("amount_vnd") or 0)
    provider_raw = str(ord_data.get("provider") or "payos").lower()
    provider_label = _PROVIDER_LABELS.get(provider_raw, provider_raw.upper())
    tx_ref = str(ord_data.get("provider_tx_id") or "").strip()
    balance_after = w_data.get("credits_balance")
    active_plan = str(w_data.get("plan") or "free")
    plan_expires_label = _fmt_date_vn(w_data.get("plan_expires_at"))

    # Defaults per event
    badge_text = "Thông báo thanh toán"
    badge_bg = _C_PRIMARY_SOFT
    badge_fg = _C_PRIMARY
    badge_icon = "♪"
    headline = title
    intro = ""
    preheader = ""
    cta_label = "Mở Ví Credit & Lịch sử giao dịch"
    cta_url = billing_url
    hero_amount_block = ""
    callout_html = ""
    plain_extra_lines: list[str] = []
    receipt_rows: list[tuple[str, str, bool]] = []

    if event == "paid":
        badge_icon = "✓"
        badge_text = "Thanh toán thành công"
        badge_bg = _C_OK_SOFT
        badge_fg = _C_OK
        subject = f"[Harmony Auralis] Thanh toán thành công — {title} ({order_code})"
        preheader = f"Đã xác nhận {_fmt_vnd(amount_vnd)} và cộng +{_fmt_credits(credits_grant)} credit vào ví Harmony Auralis."
        headline = "Cảm ơn bạn! Thanh toán đã hoàn tất"
        if item_kind == "plan" and plan_grant in _PLAN_LABELS:
            plan_name = _PLAN_LABELS[plan_grant]
            intro = (
                f"Xin chào {recipient_name}, hệ thống đã xác nhận chuyển khoản cho đơn "
                f"<strong>{_esc(order_code)}</strong>. Gói <strong>{_esc(plan_name)}</strong> cùng "
                f"<strong>+{_fmt_credits(credits_grant)} credit</strong> đã được kích hoạt ngay lập tức trên tài khoản của bạn."
            )
        else:
            intro = (
                f"Xin chào {recipient_name}, hệ thống đã xác nhận chuyển khoản cho đơn "
                f"<strong>{_esc(order_code)}</strong> và cộng <strong>+{_fmt_credits(credits_grant)} credit</strong> "
                "không hết hạn vào ví của bạn."
            )

        hero_amount_block = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:18px 0 4px;background:{_C_OK_SOFT};border:1px solid #cfe0d5;border-radius:12px;">
          <tr>
            <td style="padding:18px 20px;text-align:center;">
              <div style="font-size:12px;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;color:{_C_OK};margin-bottom:6px;">SỐ TIỀN ĐÃ THANH TOÁN</div>
              <div style="font-size:30px;font-weight:800;color:{_C_TEXT};letter-spacing:-0.02em;line-height:1.15;">{_esc(_fmt_vnd(amount_vnd))}</div>
              <div style="margin-top:10px;">
                <span style="display:inline-block;padding:5px 14px;border-radius:999px;background:{_C_SURFACE};border:1px solid #cfe0d5;color:{_C_OK};font-size:13px;font-weight:700;">+{_esc(_fmt_credits(credits_grant))} credit đã cộng vào ví</span>
              </div>
            </td>
          </tr>
        </table>
        """

        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm", _esc(title), False),
            (
                "Phân loại",
                "Gói dịch vụ (mở khóa quyền lợi gói)" if item_kind == "plan" else "Nạp lẻ Credit (không đổi gói)",
                False,
            ),
            ("Phương thức", _esc(provider_label), False),
        ]
        if tx_ref:
            receipt_rows.append(("Mã tham chiếu NH", _esc(tx_ref), True))
        receipt_rows.append(("Thời gian xác nhận", _esc(_fmt_dt_vn(ord_data.get("paid_at"))), False))
        if balance_after is not None:
            receipt_rows.append(
                ("Số dư ví hiện tại", f"<span style='color:{_C_OK};'>{_esc(_fmt_credits(int(balance_after)))} credit</span>", False)
            )

        if item_kind == "plan" and plan_grant in _PLAN_PERKS_VI:
            perks = _PLAN_PERKS_VI[plan_grant]
            plan_name = _PLAN_LABELS.get(plan_grant, plan_grant)
            exp_text = f"Hiệu lực đến <strong>{_esc(plan_expires_label)}</strong>" if plan_expires_label else "Đang kích hoạt"
            perk_items_html = "".join(
                f"<tr><td style='padding:4px 8px 4px 0;color:{_C_OK};font-weight:700;vertical-align:top;width:16px;'>✓</td>"
                f"<td style='padding:4px 0;color:{_C_TEXT};font-size:13px;line-height:1.5;'>{_esc(p)}</td></tr>"
                for p in perks
            )
            callout_html = f"""
            <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_SURFACE_MUTED};border:1px solid {_C_BORDER};border-radius:12px;">
              <tr>
                <td style="padding:16px 18px;">
                  <div style="font-size:13.5px;font-weight:700;color:{_C_TEXT};margin-bottom:4px;">Quyền lợi gói {_esc(plan_name)} đã mở khóa</div>
                  <div style="font-size:12.5px;color:{_C_TEXT_MUTED};margin-bottom:10px;">{exp_text} · Khi hết hạn, toàn bộ số dư credit vẫn được giữ nguyên.</div>
                  <table role="presentation" width="100%" cellspacing="0" cellpadding="0">{perk_items_html}</table>
                </td>
              </tr>
            </table>
            """
            plain_extra_lines.append(f"Gói kích hoạt: {plan_name}" + (f" (hiệu lực đến {plan_expires_label})" if plan_expires_label else ""))
            plain_extra_lines.extend(f"  - {p}" for p in perks)
        else:
            cur_plan_name = _PLAN_LABELS.get(active_plan, "Miễn phí")
            callout_html = f"""
            <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_SURFACE_MUTED};border:1px solid {_C_BORDER};border-radius:12px;">
              <tr>
                <td style="padding:14px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT_MUTED};">
                  <strong style="color:{_C_TEXT};">Lưu ý gói nạp lẻ:</strong> Toàn bộ credit nạp lẻ được cộng dồn và
                  <strong>không bao giờ hết hạn</strong>. Gói dịch vụ hiện tại của bạn (<strong>{_esc(cur_plan_name)}</strong>)
                  được giữ nguyên.
                </td>
              </tr>
            </table>
            """
            plain_extra_lines.append(f"Credit nạp lẻ cộng dồn không hết hạn. Gói hiện tại ({cur_plan_name}) được giữ nguyên.")

    elif event == "failed":
        badge_icon = "!"
        badge_text = "Thanh toán chưa thành công"
        badge_bg = _C_DANGER_SOFT
        badge_fg = _C_DANGER
        subject = f"[Harmony Auralis] Thanh toán chưa thành công — Đơn {order_code}"
        preheader = f"Giao dịch cho đơn {order_code} ({_fmt_vnd(amount_vnd)}) chưa thể hoàn tất. Xem chi tiết và hướng dẫn xử lý."
        headline = "Giao dịch thanh toán chưa hoàn tất"
        intro = (
            f"Xin chào {recipient_name}, hệ thống ghi nhận giao dịch cho đơn hàng "
            f"<strong>{_esc(order_code)}</strong> chưa thể xác nhận thành công nên credit chưa được cộng vào ví."
        )
        detail_reason = reason.strip() or "Giao dịch bị ngân hàng từ chối hoặc chưa đáp ứng đủ số tiền của đơn hàng."
        cta_label = "Kiểm tra & thanh toán lại"

        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm", _esc(title), False),
            ("Giá trị đơn hàng", _esc(_fmt_vnd(amount_vnd)), False),
        ]
        if paid_amount_vnd is not None:
            receipt_rows.append(("Số tiền nhận được", f"<span style='color:{_C_DANGER};'>{_esc(_fmt_vnd(paid_amount_vnd))}</span>", False))
        receipt_rows.append(("Phương thức", _esc(provider_label), False))
        receipt_rows.append(("Thời gian ghi nhận", _esc(_fmt_dt_vn(None)), False))

        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_DANGER_SOFT};border:1px solid #e7c6cb;border-radius:12px;">
          <tr>
            <td style="padding:15px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT};">
              <div style="font-weight:700;color:{_C_DANGER};margin-bottom:5px;">Lý do ghi nhận</div>
              <div>{_esc(detail_reason)}</div>
              <div style="margin-top:10px;color:{_C_TEXT_MUTED};font-size:12.5px;">
                Nếu tài khoản ngân hàng của bạn đã bị trừ tiền, đừng lo lắng — hãy phản hồi trực tiếp email này kèm
                mã đơn <strong>{_esc(order_code)}</strong> để đội ngũ Harmony Auralis đối soát và cộng bù ngay.
              </div>
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append(f"Lý do: {detail_reason}")
        plain_extra_lines.append(f"Nếu đã bị trừ tiền, vui lòng phản hồi email kèm mã đơn {order_code} để được đối soát.")

    elif event == "cancelled":
        badge_icon = "×"
        badge_text = "Đơn hàng đã hủy"
        badge_bg = _C_SURFACE_MUTED
        badge_fg = _C_TEXT_MUTED
        subject = f"[Harmony Auralis] Đơn thanh toán đã được hủy — {order_code}"
        preheader = f"Đơn hàng {order_code} ({title}) đã được hủy. Bạn có thể tạo đơn mới bất cứ lúc nào."
        headline = "Đơn thanh toán đã được hủy"
        intro = (
            f"Xin chào {recipient_name}, đơn thanh toán <strong>{_esc(order_code)}</strong> của bạn đã được hủy. "
            "Không có khoản phí nào được trừ từ Harmony Auralis."
        )
        cta_label = "Tạo đơn thanh toán mới"

        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm", _esc(title), False),
            ("Số tiền đơn hàng", _esc(_fmt_vnd(amount_vnd)), False),
            ("Trạng thái", "Đã hủy", False),
            ("Thời gian cập nhật", _esc(_fmt_dt_vn(None)), False),
        ]
        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_SURFACE_MUTED};border:1px solid {_C_BORDER};border-radius:12px;">
          <tr>
            <td style="padding:14px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT_MUTED};">
              Vui lòng <strong style="color:{_C_TEXT};">không chuyển khoản</strong> theo mã QR cũ của đơn này.
              Khi cần tiếp tục, hãy tạo đơn mới trong mục <strong>Gói &amp; Nạp Credit</strong> để nhận mã VietQR mới nhất.
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append("Vui lòng không chuyển khoản theo mã QR cũ của đơn đã hủy.")

    elif event == "expired":
        badge_icon = "⏱"
        badge_text = "Đơn hàng đã hết hạn"
        badge_bg = _C_WARN_SOFT
        badge_fg = _C_WARN
        subject = f"[Harmony Auralis] Đơn thanh toán đã hết hạn — {order_code}"
        preheader = f"Mã VietQR của đơn {order_code} đã hết hiệu lực. Tạo đơn mới chỉ trong 1 chạm."
        headline = "Phiên thanh toán VietQR đã hết hạn"
        intro = (
            f"Xin chào {recipient_name}, đơn thanh toán <strong>{_esc(order_code)}</strong> đã quá thời hạn thanh toán "
            "nên hệ thống tự động đóng phiên giao dịch để đảm bảo an toàn."
        )
        cta_label = "Tạo mã VietQR mới"

        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm", _esc(title), False),
            ("Số tiền đơn hàng", _esc(_fmt_vnd(amount_vnd)), False),
            ("Trạng thái", f"<span style='color:{_C_WARN};'>Hết hạn</span>", False),
            ("Hết hạn lúc", _esc(_fmt_dt_vn(ord_data.get("expires_at"))), False),
        ]
        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_WARN_SOFT};border:1px solid #e7d5b8;border-radius:12px;">
          <tr>
            <td style="padding:14px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT};">
              <strong>Lưu ý quan trọng:</strong> Vui lòng không chuyển khoản vào mã QR đã hết hạn. Hãy bấm nút bên dưới
              để tạo đơn mới với mã VietQR còn hiệu lực.
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append("Vui lòng không chuyển khoản vào mã QR đã hết hạn. Tạo đơn mới tại Hồ sơ.")

    elif event == "plan_expired":
        old_label = _PLAN_LABELS.get(str(old_plan or "pro"), "Pro Studio")
        badge_icon = "★"
        badge_text = "Hết hạn gói dịch vụ"
        badge_bg = _C_WARN_SOFT
        badge_fg = _C_WARN
        subject = f"[Harmony Auralis] Gói {old_label} đã hết hạn — Credit của bạn vẫn được giữ nguyên"
        preheader = f"Gói {old_label} đã kết thúc chu kỳ. Toàn bộ số dư credit trong ví vẫn được bảo toàn 100%."
        headline = f"Gói {old_label} đã kết thúc chu kỳ"
        intro = (
            f"Xin chào {recipient_name}, gói <strong>{_esc(old_label)}</strong> của bạn đã hết hạn sử dụng và tài khoản "
            "đã tự động chuyển về gói <strong>Miễn phí</strong>."
        )
        cta_label = "Gia hạn gói dịch vụ"
        receipt_rows = [
            ("Gói trước đó", _esc(old_label), False),
            ("Gói hiện tại", "Miễn phí", False),
            (
                "Số dư credit được bảo toàn",
                f"<span style='color:{_C_OK};'>{_esc(_fmt_credits(int(balance_after or 0)))} credit (100%)</span>",
                False,
            ),
            ("Thời gian cập nhật", _esc(_fmt_dt_vn(None)), False),
        ]
        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_OK_SOFT};border:1px solid #cfe0d5;border-radius:12px;">
          <tr>
            <td style="padding:14px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT};">
              <strong style="color:{_C_OK};">Toàn bộ credit của bạn vẫn an toàn:</strong> Số dư
              <strong>{_esc(_fmt_credits(int(balance_after or 0)))} credit</strong> vẫn có thể sử dụng bình thường.
              Gia hạn lại bất cứ lúc nào để tiếp tục dùng ưu tiên hàng đợi, lưu trữ mở rộng và không giới hạn chia sẻ.
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append(
            f"Số dư {_fmt_credits(int(balance_after or 0))} credit của bạn vẫn được bảo toàn 100%."
        )
    elif event == "refund_requested":
        badge_icon = "↩"
        badge_text = "Đã tiếp nhận yêu cầu hoàn tiền"
        badge_bg = _C_WARN_SOFT
        badge_fg = _C_WARN
        subject = f"[Harmony Auralis] Đã tiếp nhận yêu cầu hoàn tiền — Đơn {order_code}"
        preheader = f"Yêu cầu hoàn tiền {_fmt_vnd(amount_vnd)} cho đơn {order_code} đang chờ Quản trị viên kiểm tra."
        headline = "Yêu cầu hoàn tiền đang được kiểm tra"
        intro = (
            f"Xin chào {recipient_name}, chúng tôi đã nhận được yêu cầu hoàn tiền cho đơn hàng "
            f"<strong>{_esc(order_code)}</strong>. Quản trị viên sẽ kiểm tra giao dịch và số dư credit của đơn hàng, "
            "sau đó xử lý trong vòng <strong>1–24 giờ làm việc</strong>."
        )
        cta_label = "Theo dõi trạng thái yêu cầu"
        req_reason = str(ref_data.get("reason") or reason or "").strip()
        bank_line = " · ".join(
            p
            for p in (
                str(ref_data.get("bank_name") or "").strip(),
                str(ref_data.get("bank_account_no") or "").strip(),
                str(ref_data.get("bank_account_name") or "").strip(),
            )
            if p
        )
        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm", _esc(title), False),
            ("Số tiền yêu cầu hoàn", _esc(_fmt_vnd(amount_vnd)), False),
            ("Credit của đơn hàng", f"{_esc(_fmt_credits(credits_grant))} credit", False),
        ]
        if bank_line:
            receipt_rows.append(("Tài khoản nhận hoàn", _esc(bank_line), False))
        receipt_rows.append(("Thời gian gửi", _esc(_fmt_dt_vn(ref_data.get("created_at"))), False))

        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_SURFACE_MUTED};border:1px solid {_C_BORDER};border-radius:12px;">
          <tr>
            <td style="padding:14px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT};">
              <div style="font-weight:700;margin-bottom:4px;">Lý do bạn gửi:</div>
              <div style="color:{_C_TEXT_MUTED};">{_esc(req_reason or "Yêu cầu hoàn tiền do nạp nhầm.")}</div>
              <div style="margin-top:10px;font-size:12.5px;color:{_C_TEXT_MUTED};">
                <strong>Lưu ý:</strong> Vui lòng hạn chế sử dụng số credit thuộc đơn hàng này trong thời gian chờ duyệt
                để quá trình đối soát và hoàn tiền diễn ra nhanh nhất.
              </div>
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append(f"Lý do yêu cầu: {req_reason}")
        if bank_line:
            plain_extra_lines.append(f"Tài khoản nhận hoàn: {bank_line}")

    elif event == "refund_approved":
        badge_icon = "✓"
        badge_text = "Đã hoàn tiền thành công"
        badge_bg = _C_OK_SOFT
        badge_fg = _C_OK
        subject = f"[Harmony Auralis] Đã hoàn tiền {_fmt_vnd(amount_vnd)} — Đơn {order_code}"
        preheader = f"Yêu cầu hoàn tiền cho đơn {order_code} đã được duyệt và thực hiện."
        headline = "Hoàn tiền thành công"
        intro = (
            f"Xin chào {recipient_name}, Quản trị viên Harmony Auralis đã kiểm tra và "
            f"<strong>duyệt hoàn tiền</strong> cho đơn hàng <strong>{_esc(order_code)}</strong>. "
            "Số credit / quyền lợi tương ứng đã được điều chỉnh lại trên tài khoản của bạn."
        )
        cta_label = "Xem lịch sử Ví Credit"
        refund_tx_ref = str(ref_data.get("refund_tx_ref") or "").strip()
        admin_note = str(ref_data.get("admin_note") or reason or "").strip()
        reclaimed = int(ref_data.get("credits_reclaimed") or 0)
        reverted_plan = ref_data.get("plan_reverted_to")
        bank_line = " · ".join(
            p
            for p in (
                str(ref_data.get("bank_name") or "").strip(),
                str(ref_data.get("bank_account_no") or "").strip(),
                str(ref_data.get("bank_account_name") or "").strip(),
            )
            if p
        )
        hero_amount_block = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:18px 0 4px;background:{_C_OK_SOFT};border:1px solid #cfe0d5;border-radius:12px;">
          <tr>
            <td style="padding:18px 20px;text-align:center;">
              <div style="font-size:12px;font-weight:700;letter-spacing:0.06em;text-transform:uppercase;color:{_C_OK};margin-bottom:6px;">SỐ TIỀN ĐÃ HOÀN LẠI</div>
              <div style="font-size:30px;font-weight:800;color:{_C_TEXT};letter-spacing:-0.02em;line-height:1.15;">{_esc(_fmt_vnd(amount_vnd))}</div>
              <div style="margin-top:10px;">
                <span style="display:inline-block;padding:5px 14px;border-radius:999px;background:{_C_SURFACE};border:1px solid #cfe0d5;color:{_C_TEXT};font-size:13px;font-weight:600;">Đã thu hồi −{_esc(_fmt_credits(reclaimed))} credit từ đơn hàng</span>
              </div>
            </td>
          </tr>
        </table>
        """
        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm hoàn tiền", _esc(title), False),
        ]
        if bank_line:
            receipt_rows.append(("Tài khoản nhận hoàn", _esc(bank_line), False))
        if refund_tx_ref:
            receipt_rows.append(("Mã GD hoàn tiền", _esc(refund_tx_ref), True))
        receipt_rows.append(("Thời gian duyệt", _esc(_fmt_dt_vn(ref_data.get("reviewed_at"))), False))
        if balance_after is not None:
            receipt_rows.append(("Số dư ví sau điều chỉnh", f"{_esc(_fmt_credits(int(balance_after)))} credit", False))
        if reverted_plan:
            receipt_rows.append(("Gói hiện tại", _esc(_PLAN_LABELS.get(str(reverted_plan), str(reverted_plan))), False))

        note_text = admin_note or "Giao dịch hoàn tiền đã được chuyển về tài khoản ngân hàng của bạn."
        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_SURFACE_MUTED};border:1px solid {_C_BORDER};border-radius:12px;">
          <tr>
            <td style="padding:14px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT};">
              <div style="font-weight:700;margin-bottom:4px;">Ghi chú từ Quản trị viên:</div>
              <div style="color:{_C_TEXT_MUTED};">{_esc(note_text)}</div>
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append(f"Số tiền hoàn: {_fmt_vnd(amount_vnd)} (thu hồi -{reclaimed} credit)")
        if refund_tx_ref:
            plain_extra_lines.append(f"Mã giao dịch hoàn tiền: {refund_tx_ref}")
        if admin_note:
            plain_extra_lines.append(f"Ghi chú quản trị: {admin_note}")

    elif event == "refund_rejected":
        badge_icon = "!"
        badge_text = "Yêu cầu hoàn tiền chưa được duyệt"
        badge_bg = _C_DANGER_SOFT
        badge_fg = _C_DANGER
        subject = f"[Harmony Auralis] Phản hồi yêu cầu hoàn tiền — Đơn {order_code}"
        preheader = f"Quản trị viên đã xem xét yêu cầu hoàn tiền cho đơn {order_code}."
        headline = "Yêu cầu hoàn tiền chưa thể chấp thuận"
        intro = (
            f"Xin chào {recipient_name}, Quản trị viên đã kiểm tra yêu cầu hoàn tiền cho đơn hàng "
            f"<strong>{_esc(order_code)}</strong> nhưng rất tiếc chưa thể duyệt hoàn tiền theo chính sách hiện hành."
        )
        cta_label = "Xem Ví Credit của bạn"
        admin_note = str(ref_data.get("admin_note") or reason or "Đơn hàng chưa đáp ứng điều kiện hoàn tiền.").strip()
        receipt_rows = [
            ("Mã đơn hàng", _esc(order_code), True),
            ("Sản phẩm", _esc(title), False),
            ("Số tiền đơn hàng", _esc(_fmt_vnd(amount_vnd)), False),
            ("Thời gian phản hồi", _esc(_fmt_dt_vn(ref_data.get("reviewed_at"))), False),
        ]
        if balance_after is not None:
            receipt_rows.append(("Số dư ví hiện tại", f"{_esc(_fmt_credits(int(balance_after)))} credit", False))
        callout_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;background:{_C_DANGER_SOFT};border:1px solid #e7c6cb;border-radius:12px;">
          <tr>
            <td style="padding:15px 18px;font-size:13px;line-height:1.55;color:{_C_TEXT};">
              <div style="font-weight:700;color:{_C_DANGER};margin-bottom:5px;">Lý do từ Quản trị viên</div>
              <div>{_esc(admin_note)}</div>
              <div style="margin-top:10px;font-size:12.5px;color:{_C_TEXT_MUTED};">
                Toàn bộ credit và quyền lợi gói của bạn vẫn được giữ nguyên. Nếu bạn cần trao đổi thêm, vui lòng phản
                hồi trực tiếp email này kèm mã đơn <strong>{_esc(order_code)}</strong>.
              </div>
            </td>
          </tr>
        </table>
        """
        plain_extra_lines.append(f"Lý do từ chối: {admin_note}")
        plain_extra_lines.append("Credit và gói dịch vụ hiện tại của bạn vẫn được giữ nguyên.")
    else:
        subject = f"[Harmony Auralis] Cập nhật đơn thanh toán {order_code}".strip()
        preheader = f"Cập nhật trạng thái thanh toán cho đơn {order_code}."
        intro = f"Xin chào {recipient_name}, trạng thái đơn thanh toán của bạn vừa được cập nhật."

    receipt_table_html = ""
    if receipt_rows:
        receipt_table_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:20px;background:{_C_SURFACE};border:1px solid {_C_BORDER};border-radius:12px;">
          <tr>
            <td style="padding:6px 18px;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                {_render_receipt_rows(receipt_rows)}
              </table>
            </td>
          </tr>
        </table>
        """

    html_body = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1.0" />
  <title>{_esc(subject)}</title>
</head>
<body style="margin:0;padding:0;background-color:{_C_BG};color:{_C_TEXT};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;">
  <!-- Hidden Inbox Preheader -->
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent;font-size:1px;line-height:1px;">
    {_esc(preheader)}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
  </div>

  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:{_C_BG};padding:28px 14px 40px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:580px;background-color:{_C_SURFACE};border:1px solid {_C_BORDER};border-radius:18px;overflow:hidden;box-shadow:0 8px 28px rgba(53,45,60,0.06);">
          <!-- Top Brand Accent Bar -->
          <tr>
            <td style="height:4px;background-color:{_C_PRIMARY};font-size:0;line-height:0;">&nbsp;</td>
          </tr>

          <!-- Masthead -->
          <tr>
            <td style="padding:22px 28px 16px;border-bottom:1px solid {_C_BORDER};">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                <tr>
                  <td style="vertical-align:middle;">
                    <span style="display:inline-block;width:30px;height:30px;line-height:30px;text-align:center;border-radius:9px;background-color:{_C_EBONY};color:#ffffff;font-size:16px;font-weight:700;vertical-align:middle;margin-right:10px;">♪</span>
                    <span style="font-size:16px;font-weight:800;letter-spacing:0.04em;color:{_C_TEXT};vertical-align:middle;">HARMONY AURALIS</span>
                  </td>
                  <td style="text-align:right;vertical-align:middle;font-size:12px;color:{_C_TEXT_MUTED};">
                    Biên lai &amp; Thông báo ví
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Main Body -->
          <tr>
            <td style="padding:26px 28px 28px;">
              <!-- Status Pill -->
              <div style="margin-bottom:14px;">
                <span style="display:inline-block;padding:5px 12px;border-radius:999px;background-color:{badge_bg};color:{badge_fg};font-size:12px;font-weight:700;letter-spacing:0.01em;">
                  {_esc(badge_icon)}&nbsp;&nbsp;{_esc(badge_text)}
                </span>
              </div>

              <h1 style="margin:0 0 10px;font-size:22px;font-weight:800;line-height:1.3;color:{_C_TEXT};letter-spacing:-0.015em;">
                {_esc(headline)}
              </h1>

              <p style="margin:0;font-size:14.5px;line-height:1.65;color:{_C_TEXT_MUTED};">
                {intro}
              </p>

              {hero_amount_block}
              {receipt_table_html}
              {callout_html}

              <!-- Primary CTA -->
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:24px;">
                <tr>
                  <td align="center">
                    <a href="{_esc(cta_url)}" target="_blank" rel="noopener noreferrer" style="display:inline-block;padding:12px 26px;border-radius:10px;background-color:{_C_PRIMARY};color:#ffffff;font-size:14px;font-weight:700;text-decoration:none;letter-spacing:0.01em;">
                      {_esc(cta_label)} →
                    </a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Editorial Footer -->
          <tr>
            <td style="padding:18px 28px 22px;background-color:{_C_SURFACE_MUTED};border-top:1px solid {_C_BORDER};text-align:center;">
              <p style="margin:0 0 6px;font-size:12.5px;font-weight:600;color:{_C_TEXT};">
                Harmony Auralis · Không gian Piano &amp; Âm nhạc thông minh
              </p>
              <p style="margin:0;font-size:11.5px;line-height:1.55;color:{_C_TEXT_MUTED};">
                Email này được gửi tự động tới <strong>{_esc(to_email)}</strong>.
                Cần hỗ trợ đối soát giao dịch? Liên hệ
                <a href="mailto:{_esc(support_addr)}" style="color:{_C_PRIMARY};text-decoration:none;font-weight:600;">{_esc(support_addr)}</a>.
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    # Clean plain-text fallback for non-HTML clients
    plain_lines = [
        "HARMONY AURALIS — THÔNG BÁO THANH TOÁN",
        "========================================",
        f"Trạng thái: {badge_text}",
        f"{headline}",
        "",
    ]
    if order_code:
        plain_lines.append(f"Mã đơn hàng: {order_code}")
    if ord_data:
        plain_lines.append(f"Sản phẩm: {title}")
        plain_lines.append(f"Số tiền: {_fmt_vnd(amount_vnd)}")
        if event == "paid":
            plain_lines.append(f"Credit đã cộng: +{_fmt_credits(credits_grant)} credit")
        if tx_ref:
            plain_lines.append(f"Mã tham chiếu ngân hàng: {tx_ref}")
    if balance_after is not None:
        plain_lines.append(f"Số dư ví hiện tại: {_fmt_credits(int(balance_after))} credit")
    if plain_extra_lines:
        plain_lines.append("")
        plain_lines.extend(plain_extra_lines)
    plain_lines.extend(
        [
            "",
            f"Xem chi tiết tại: {billing_url}",
            f"Hỗ trợ: {support_addr}",
        ]
    )
    plain_text = "\n".join(plain_lines)
    return subject, plain_text, html_body


def _deliver_smtp(cfg: SmtpConfig, msg: EmailMessage) -> None:
    if cfg.use_ssl:
        with smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=15) as smtp:
            if cfg.username and cfg.password:
                smtp.login(cfg.username, cfg.password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(cfg.host, cfg.port, timeout=15) as smtp:
            smtp.ehlo()
            if cfg.use_tls:
                smtp.starttls()
                smtp.ehlo()
            if cfg.username and cfg.password:
                smtp.login(cfg.username, cfg.password)
            smtp.send_message(msg)


def send_billing_notification(
    event: str,
    *,
    to_email: str | None,
    order: dict[str, Any] | None = None,
    wallet: dict[str, Any] | None = None,
    refund: dict[str, Any] | None = None,
    reason: str = "",
    paid_amount_vnd: int | None = None,
    old_plan: str | None = None,
    async_send: bool = True,
) -> bool:
    """Render and send a branded HTML billing email.

    Returns True if dispatched/queued, False if skipped (missing email or disabled).
    Never raises exceptions into payment settlement callers.
    """
    recipient = (to_email or "").strip()
    if not recipient or "@" not in recipient:
        return False

    cfg = get_smtp_config()
    if cfg.mode == "disabled":
        return False

    subject, plain_text, html_body = build_billing_email(
        event,
        to_email=recipient,
        order=order,
        wallet=wallet,
        refund=refund,
        reason=reason,
        paid_amount_vnd=paid_amount_vnd,
        old_plan=old_plan,
        app_base_url=cfg.app_base_url,
        support_email=cfg.from_email,
    )

    if cfg.mode == "console":
        log.info(
            "[BillingEmail:console] event=%s to=%s subject=%r order=%s",
            event,
            recipient,
            subject,
            (order or {}).get("order_code"),
        )
        return True

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = _format_from_header(cfg.from_email)
    msg["To"] = recipient
    msg["Reply-To"] = parseaddr(cfg.from_email)[1] or cfg.from_email
    msg.set_content(plain_text, charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")

    def _run() -> None:
        try:
            _deliver_smtp(cfg, msg)
            log.info(
                "[BillingEmail:sent] event=%s to=%s order=%s",
                event,
                recipient,
                (order or {}).get("order_code"),
            )
        except Exception as exc:
            log.warning(
                "[BillingEmail:failed] event=%s to=%s order=%s err=%s",
                event,
                recipient,
                (order or {}).get("order_code"),
                exc,
            )

    if async_send:
        threading.Thread(
            target=_run,
            name=f"billing-mail-{event}",
            daemon=True,
        ).start()
    else:
        _run()
    return True

