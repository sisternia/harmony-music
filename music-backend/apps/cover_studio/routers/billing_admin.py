"""Jobs, GPU usage metering, PayOS/VietQR billing, webhooks, refunds, storage & admin routes."""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, HTTPException, Request

from ..auth_guard import (
    assert_resource_access,
    can_view_owned_item,
    client_identity,
    require_admin_user,
    resolve_request_user,
)
from ..payos_client import get_payos_config, verify_payos_webhook_payload
from ..schemas import (
    AdminRefundApproveIn,
    AdminRefundRejectIn,
    AdminServerStatusIn,
    AdminUserLockIn,
    AdminWalletTopupIn,
    BillingOrderCreateIn,
    RefundRequestCreateIn,
)
from ..usage_store import (
    BILLING_CATALOG,
    PLAN_ENTITLEMENTS,
    estimate_job_credits,
    extract_order_code_from_text,
    get_credit_pricing_meta,
    get_payment_gateway_config,
    verify_payment_webhook_signature,
)
from .context import AppContext


def build_billing_admin_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------ Jobs & Usage Metering
    @router.get("/api/jobs")
    def list_jobs(request: Request, project: str | None = None):
        user = resolve_request_user(request)
        return [j.to_dict() for j in ctx.runner.jobs(project) if can_view_owned_item(j.owner_id, user)]

    @router.delete("/api/jobs/{job_id}")
    def cancel_job(job_id: str, request: Request):
        user = resolve_request_user(request)
        existing = ctx.runner.get(job_id)
        if existing is None:
            raise HTTPException(404, f"Không tìm thấy tác vụ: {job_id}")
        assert_resource_access(existing.owner_id, user, "tác vụ")
        job = ctx.runner.cancel(job_id)
        if job is None:
            raise HTTPException(404, f"Không tìm thấy tác vụ: {job_id}")
        return job.to_dict()

    @router.get("/api/usage/me")
    def get_my_usage(request: Request):
        user = resolve_request_user(request, required=False)
        return ctx.usage.get_user_summary(user)

    @router.get("/api/usage/estimate")
    def get_usage_estimate(kind: str = "transcribe", count: int = 1, duration_sec: float | None = None):
        return estimate_job_credits(kind, count=count, duration_sec=duration_sec)

    # ------------------------------------------------------------ Billing, VietQR & Payment Webhooks
    @router.get("/api/billing/catalog")
    def get_billing_catalog():
        return {
            "items": list(BILLING_CATALOG),
            "gateway": get_payment_gateway_config(),
            "credit_pricing": get_credit_pricing_meta(),
            "plan_entitlements": dict(PLAN_ENTITLEMENTS),
        }

    @router.post("/api/billing/orders")
    def create_billing_order(body: BillingOrderCreateIn, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        ctx.rate_limiter.check("uploads", client_identity(request, user))
        return ctx.usage.create_payment_order(user, body.sku)

    @router.get("/api/billing/orders")
    def list_billing_orders(request: Request, limit: int = 20):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return {"orders": ctx.usage.list_payment_orders(user, limit=limit)}

    @router.get("/api/billing/orders/{order_code}")
    def get_billing_order(order_code: str, request: Request, sync: bool = True):
        user = resolve_request_user(request, required=True)
        assert user is not None
        if sync:
            return ctx.usage.sync_payment_order_with_gateway(order_code, user=user)
        return ctx.usage.get_payment_order(order_code, user=user)

    @router.post("/api/billing/orders/sync-payos/{payos_order_code}")
    def sync_billing_order_by_payos_code(payos_order_code: int, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        order_code = ctx.usage.find_order_code_by_payos_code(payos_order_code)
        if not order_code:
            raise HTTPException(404, f"Không tìm thấy đơn PayOS: {payos_order_code}")
        return ctx.usage.sync_payment_order_with_gateway(order_code, user=user)

    @router.post("/api/billing/orders/{order_code}/cancel")
    def cancel_billing_order(order_code: str, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return ctx.usage.cancel_payment_order(order_code, user=user)

    @router.post("/api/billing/orders/{order_code}/simulate-paid")
    def simulate_billing_order_paid(order_code: str, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        gw = get_payment_gateway_config()
        if not gw["sandbox_enabled"]:
            raise HTTPException(
                403,
                "Chế độ mô phỏng thanh toán Sandbox đang tắt. Vui lòng chuyển khoản VietQR để hệ thống xác nhận tự động.",
            )
        return ctx.usage.confirm_payment_order(
            order_code,
            provider="sandbox",
            provider_tx_id=f"SBX-{uuid.uuid4().hex[:10].upper()}",
            expected_user_id=None if user.is_admin else user.user_id,
        )

    @router.post("/api/billing/webhooks/payos")
    async def payos_webhook(request: Request):
        """Official PayOS v2 webhook endpoint (verified with PAYOS_CHECKSUM_KEY sorted-key HMAC-SHA256)."""
        payos_cfg = get_payos_config()
        if not payos_cfg.configured:
            raise HTTPException(503, "PayOS chưa được cấu hình PAYOS_CLIENT_ID / PAYOS_API_KEY / PAYOS_CHECKSUM_KEY.")
        raw_body = await request.body()
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except ValueError as exc:
            raise HTTPException(400, "Payload webhook PayOS JSON không hợp lệ.") from exc
        if not isinstance(payload, dict):
            raise HTTPException(400, "Payload webhook PayOS phải là JSON object.")

        if not verify_payos_webhook_payload(payload, payos_cfg.checksum_key):
            raise HTTPException(401, "Chữ ký webhook PayOS không hợp lệ.")

        data = payload.get("data") or {}
        raw_payos_code = data.get("orderCode")
        desc = str(data.get("description") or "")

        # Official PayOS webhook-registration verification test payload (orderCode == 123)
        if str(raw_payos_code) == "123":
            return {"success": True, "ok": True, "verified": True, "test": True}

        order_code: str | None = None
        if raw_payos_code is not None:
            try:
                order_code = ctx.usage.find_order_code_by_payos_code(int(raw_payos_code))
            except (TypeError, ValueError):
                order_code = None
        if not order_code:
            order_code = extract_order_code_from_text(desc)

        raw_amount = data.get("amount")
        amount_vnd: int | None = None
        if raw_amount is not None:
            try:
                amount_vnd = int(round(float(raw_amount)))
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "Số tiền giao dịch PayOS không hợp lệ.") from exc

        if str(payload.get("code") or "") != "00" or (data.get("code") is not None and str(data.get("code")) != "00"):
            if order_code:
                fail_desc = str(data.get("desc") or payload.get("desc") or "Cổng thanh toán PayOS báo giao dịch không thành công.").strip()
                ctx.usage.notify_payment_failed(
                    order_code,
                    reason=fail_desc,
                    paid_amount_vnd=amount_vnd,
                )
            return {"success": True, "ok": True, "ignored": True, "reason": "non_success_code"}

        if not order_code:
            return {"success": True, "ok": True, "ignored": True, "reason": "order_not_found"}

        tx_id = str(data.get("reference") or data.get("paymentLinkId") or f"PAYOS-{raw_payos_code}").strip()
        result = ctx.usage.confirm_payment_order(
            order_code,
            amount_vnd=amount_vnd,
            provider_tx_id=tx_id,
            provider="payos",
        )
        return {"success": True, "ok": True, **result}

    @router.post("/api/billing/webhooks/payment")
    async def payment_webhook(request: Request):
        gw = get_payment_gateway_config()
        if not gw["webhook_configured"]:
            raise HTTPException(503, "Webhook thanh toán chưa được cấu hình PAYMENT_WEBHOOK_SECRET.")
        raw_body = await request.body()
        if not verify_payment_webhook_signature(request.headers, raw_body):
            raise HTTPException(401, "Chữ ký hoặc khóa xác thực webhook thanh toán không hợp lệ.")
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except ValueError as exc:
            raise HTTPException(400, "Payload webhook JSON không hợp lệ.") from exc
        if not isinstance(payload, dict):
            raise HTTPException(400, "Payload webhook phải là JSON object.")

        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        transfer_type = str(data.get("transferType") or payload.get("transferType") or "").lower()
        if transfer_type == "out":
            return {"ok": True, "ignored": True, "reason": "outgoing_transfer"}

        raw_code = data.get("order_code") or payload.get("order_code")
        text_candidates = [
            raw_code,
            data.get("content"),
            data.get("description"),
            payload.get("content"),
            payload.get("description"),
        ]
        order_code = None
        for cand in text_candidates:
            if cand:
                extracted = extract_order_code_from_text(str(cand))
                if extracted:
                    order_code = extracted
                    break
        if not order_code:
            return {"ok": True, "ignored": True, "reason": "no_matching_order_code"}

        raw_amount = (
            data.get("transferAmount")
            or data.get("amount_vnd")
            or data.get("amount")
            or payload.get("transferAmount")
            or payload.get("amount_vnd")
            or payload.get("amount")
        )
        amount_vnd: int | None = None
        if raw_amount is not None:
            try:
                amount_vnd = int(round(float(raw_amount)))
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "Số tiền giao dịch không hợp lệ.") from exc

        tx_id = str(
            data.get("referenceCode")
            or data.get("reference")
            or data.get("transaction_id")
            or data.get("id")
            or payload.get("id")
            or ""
        ).strip()
        provider_name = str(data.get("gateway") or payload.get("provider") or "sepay").strip().lower() or "webhook"
        result = ctx.usage.confirm_payment_order(
            order_code,
            amount_vnd=amount_vnd,
            provider_tx_id=tx_id,
            provider=provider_name,
        )
        return {"ok": True, **result}

    @router.get("/api/billing/transactions")
    def list_billing_transactions(request: Request, limit: int = 40):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return {"transactions": ctx.usage.list_wallet_transactions(user, limit=limit)}

    @router.post("/api/billing/orders/{order_code}/refund-request")
    def create_billing_refund_request(order_code: str, body: RefundRequestCreateIn, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        ctx.rate_limiter.check("uploads", client_identity(request, user))
        return ctx.usage.create_refund_request(
            user,
            order_code,
            reason=body.reason,
            bank_name=body.bank_name,
            bank_account_no=body.bank_account_no,
            bank_account_name=body.bank_account_name,
        )

    @router.get("/api/billing/refunds")
    def list_my_billing_refunds(request: Request, limit: int = 30):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return {"refunds": ctx.usage.list_user_refund_requests(user, limit=limit)}

    @router.get("/api/storage/me")
    def get_my_storage(request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        summary_data = ctx.usage.get_user_summary(user)
        ent = summary_data.get("entitlements") or {}
        plan = str(ent.get("plan") or (summary_data.get("wallet") or {}).get("plan") or "free")
        return ctx.media.get_owner_usage(user.user_id, user.email, plan=plan)

    @router.get("/api/shares/me")
    def get_my_shares(request: Request):
        user = resolve_request_user(request, required=True)
        ent = ctx.usage.get_user_entitlements(user)
        return {
            "shares": ctx.usage.list_user_shares(user),
            "limit": ent.get("max_public_shares"),
            "plan": ent.get("plan"),
        }

    # ------------------------------------------------------------ Admin
    @router.get("/api/admin/server-status")
    def admin_get_server_status(request: Request):
        require_admin_user(request)
        status = ctx.usage.get_server_status()
        active_jobs = [j for j in ctx.runner.jobs() if j.active]
        queued_jobs = [j for j in active_jobs if j.state == "queued"]
        return {
            **status,
            "active_jobs_count": len(active_jobs),
            "queued_jobs_count": len(queued_jobs),
        }

    @router.post("/api/admin/server-status")
    def admin_set_server_status(body: AdminServerStatusIn, request: Request):
        admin = require_admin_user(request)
        updated = ctx.usage.set_server_status(
            is_closed=body.is_closed,
            message=body.message,
            estimated_reopen=body.estimated_reopen,
            updated_by=admin.email or f"admin#{admin.user_id}",
        )
        cancelled_queued = 0
        if body.is_closed and body.cancel_queued_jobs:
            for job in list(ctx.runner.jobs()):
                if job.state == "queued":
                    if ctx.runner.cancel(job.id) is not None:
                        cancelled_queued += 1
        active_jobs = [j for j in ctx.runner.jobs() if j.active]
        queued_jobs = [j for j in active_jobs if j.state == "queued"]
        return {
            **updated,
            "cancelled_queued_jobs": cancelled_queued,
            "active_jobs_count": len(active_jobs),
            "queued_jobs_count": len(queued_jobs),
        }

    @router.get("/api/admin/usage")
    def get_admin_usage(request: Request):
        require_admin_user(request)
        return ctx.usage.get_admin_analytics()

    @router.post("/api/admin/wallets/{user_id}/credits")
    def admin_topup_wallet(user_id: int, body: AdminWalletTopupIn, request: Request):
        require_admin_user(request)
        return ctx.usage.topup_wallet(
            user_id,
            add_credits=body.add_credits,
            plan=body.plan,
            email=body.email,
        )

    @router.post("/api/admin/users/{user_id}/lock")
    def admin_set_user_lock(user_id: int, body: AdminUserLockIn, request: Request):
        admin = require_admin_user(request)
        if body.locked and int(user_id) == int(admin.user_id):
            raise HTTPException(400, "Không thể tự khóa tài khoản của chính mình.")
        return ctx.usage.set_user_locked(
            user_id=user_id,
            locked=body.locked,
            reason=body.reason,
            updated_by=admin.email or f"admin#{admin.user_id}",
        )

    @router.get("/api/admin/refunds")
    def admin_list_refunds(request: Request, status: str | None = None, limit: int = 100):
        require_admin_user(request)
        return {"refunds": ctx.usage.list_all_refund_requests(status=status, limit=limit)}

    @router.post("/api/admin/refunds/{refund_id}/approve")
    def admin_approve_refund(refund_id: int, body: AdminRefundApproveIn, request: Request):
        admin = require_admin_user(request)
        return ctx.usage.approve_refund_request(
            refund_id,
            admin,
            admin_note=body.admin_note,
            refund_tx_ref=body.refund_tx_ref,
            force_if_insufficient_credits=body.force_if_insufficient_credits,
        )

    @router.post("/api/admin/refunds/{refund_id}/reject")
    def admin_reject_refund(refund_id: int, body: AdminRefundRejectIn, request: Request):
        admin = require_admin_user(request)
        return ctx.usage.reject_refund_request(
            refund_id,
            admin,
            admin_note=body.admin_note,
        )

    @router.post("/api/admin/orders/sync-payos")
    def admin_sync_pending_payos_orders(request: Request, include_recent_expired: bool = True, limit: int = 20):
        require_admin_user(request)
        return ctx.usage.reconcile_pending_payos_orders(
            max_orders=limit,
            include_recent_expired=include_recent_expired,
        )

    @router.post("/api/admin/orders/{order_code}/sync-payos")
    def admin_sync_single_payos_order(order_code: str, request: Request):
        admin = require_admin_user(request)
        return ctx.usage.sync_payment_order_with_gateway(order_code, user=admin, check_expired=True)

    @router.post("/api/admin/orders/{order_code}/refund")
    def admin_direct_refund_order(order_code: str, body: AdminRefundApproveIn, request: Request):
        admin = require_admin_user(request)
        return ctx.usage.direct_admin_refund_order(
            order_code,
            admin,
            admin_note=body.admin_note,
            refund_tx_ref=body.refund_tx_ref,
            force_if_insufficient_credits=body.force_if_insufficient_credits,
        )

    # ------------------------------------------------------------ Admin Observability & Alerts (P2-03)
    @router.get("/api/admin/monitoring")
    def admin_get_monitoring(request: Request, limit: int = 40):
        require_admin_user(request)
        return ctx.monitor.snapshot(
            active_jobs=ctx.runner.active_jobs(),
            alert_limit=max(1, min(200, int(limit))),
        )

    @router.post("/api/admin/monitoring/alerts/{alert_id}/ack")
    def admin_ack_alert(alert_id: int, request: Request):
        admin = require_admin_user(request)
        return ctx.usage.acknowledge_system_alert(
            alert_id,
            by_email=admin.email or f"admin#{admin.user_id}",
        )

    @router.post("/api/admin/monitoring/alerts/ack-all")
    def admin_ack_all_alerts(request: Request):
        admin = require_admin_user(request)
        return ctx.usage.acknowledge_all_alerts(
            by_email=admin.email or f"admin#{admin.user_id}",
        )

    @router.post("/api/admin/monitoring/test-alert")
    def admin_send_test_alert(request: Request):
        admin = require_admin_user(request)
        return ctx.monitor.send_test_alert(
            triggered_by=admin.email or f"admin#{admin.user_id}",
        )

    return router

