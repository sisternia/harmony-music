import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  formatDateOnly,
  formatDateTime,
  formatStorageQuota,
  labelPlan,
} from "@/components/common";
import {
  api,
  type BillingCatalogItem,
  type PaymentOrder,
  type PlanEntitlements,
  type WalletTransaction,
} from "@/features/user/studio/api";
import { formatVnd } from "@/features/user/studio/utils/credits";

type Props = {
  currentPlan: string;
  planLoaded?: boolean;
  balance: number;
  planExpiresAt?: string | null;
  entitlements?: PlanEntitlements;
  initialSku?: string | null;
  onClearInitialSku?: () => void;
  payosReturnAction?: string | null;
  payosReturnOrderCode?: number | null;
  onClearPayosReturn?: () => void;
  onNotify: (msg: string) => void;
};

const PLAN_RANK: Record<string, number> = {
  free: 0,
  pro: 1,
  academy: 2,
};

type TxFilter = "all" | "credit" | "debit";

const TX_TYPE_LABELS: Record<string, string> = {
  signup_bonus: "Quà chào mừng",
  purchase: "Nạp / Mua gói",
  job_charge: "Xử lý bài nhạc",
  job_refund: "Hoàn credit tự động",
  order_refund: "Hoàn tiền đơn hàng",
  admin_adjust: "Điều chỉnh ví",
  plan_expired: "Hết hạn gói",
};

const ORDER_STATUS_LABELS: Record<string, { text: string; tone: "ok" | "warn" | "muted" }> = {
  paid: { text: "Đã thanh toán", tone: "ok" },
  pending: { text: "Chờ chuyển khoản", tone: "warn" },
  cancelled: { text: "Đã hủy", tone: "muted" },
  expired: { text: "Hết hạn", tone: "muted" },
  refunded: { text: "Đã hoàn tiền", tone: "muted" },
};

const REFUND_QUICK_REASONS = [
  "Nạp nhầm gói dịch vụ",
  "Chuyển khoản nhầm 2 lần",
  "Chọn nhầm gói nạp credit",
  "Chưa có nhu cầu sử dụng",
];

const PLAN_FEATURES: Record<string, string[]> = {
  free: [
    "Tập đàn Piano 88 phím, chỉnh nốt & xuất bản nhạc tức thì",
    "Chuyển soạn từng trình độ (4 cấp) & tự động gợi ý số ngón",
    "Tạo tối đa 2 phiên bản/lượt · Hàng đợi tiêu chuẩn",
    "500 MB lưu trữ · 3 link chia sẻ · 2 bài Songscription",
  ],
  pro: [
    "Toàn bộ tính năng gói Miễn phí + ưu tiên hàng đợi cao",
    "Tạo cùng lúc tối đa 3 phiên bản Piano mỗi lượt",
    "Songscription tách lời & karaoke đa ngôn ngữ không giới hạn",
    "2 GB lưu trữ thư viện & chia sẻ link không giới hạn",
  ],
  academy: [
    "Toàn bộ tính năng gói Pro Studio + ưu tiên hàng đợi cao nhất",
    "Tạo trọn bộ học liệu 4 trình độ & 4 bản nhạc trong 1 chạm",
    "10 GB lưu trữ thư viện giảng dạy & chia sẻ không giới hạn",
    "Quyền sử dụng cho lớp học, trung tâm âm nhạc & hỗ trợ riêng",
  ],
};

function toCleanVietQrUrl(url: string): string {
  if (!url) return "";
  return url.replace(/-(?:compact2|compact|print)\.png(\?|$)/i, "-qr_only.png$1");
}

function formatCountdown(expiresIso: string | undefined, nowMs: number): string | null {
  if (!expiresIso) return null;
  const end = Date.parse(expiresIso);
  if (Number.isNaN(end)) return null;
  const remainSec = Math.max(0, Math.floor((end - nowMs) / 1000));
  const mins = Math.floor(remainSec / 60);
  const secs = remainSec % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function LockShieldIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
}

function SandboxQrGraphic({ code }: { code: string }) {
  // Deterministic decorative QR-like pattern (pure CSS token colors, zero literal colors)
  const cells: boolean[] = [];
  let hash = 2166136261;
  for (let i = 0; i < code.length; i++) {
    hash ^= code.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  for (let r = 0; r < 9; r++) {
    for (let c = 0; c < 9; c++) {
      const corner = (r < 3 && c < 3) || (r < 3 && c > 5) || (r > 5 && c < 3);
      if (corner) {
        const edge = r === 0 || r === 2 || r === 6 || r === 8 || c === 0 || c === 2 || c === 6 || c === 8;
        const center = (r === 1 && (c === 1 || c === 7)) || (r === 7 && c === 1);
        cells.push(edge || center);
      } else {
        hash ^= (r * 13 + c * 7 + 17);
        hash = Math.imul(hash, 16777619);
        cells.push((hash >>> 0) % 2 === 0);
      }
    }
  }
  return (
    <div className="pb-qr-sandbox" aria-label={`Mã VietQR mô phỏng cho đơn ${code}`}>
      <svg viewBox="0 0 90 90" className="pb-qr-svg" aria-hidden="true">
        {cells.map((on, idx) =>
          on ? (
            <rect
              key={idx}
              x={(idx % 9) * 10 + 1}
              y={Math.floor(idx / 9) * 10 + 1}
              width="8"
              height="8"
              rx="1.5"
              fill="currentColor"
            />
          ) : null,
        )}
      </svg>
      <span className="pb-qr-caption">VietQR · Chế độ Sandbox</span>
    </div>
  );
}

export function ProfileBillingSection({
  currentPlan,
  planLoaded = true,
  balance,
  planExpiresAt,
  entitlements,
  initialSku,
  onClearInitialSku,
  payosReturnAction,
  payosReturnOrderCode,
  onClearPayosReturn,
  onNotify,
}: Props) {
  const qc = useQueryClient();
  const [yearly, setYearly] = useState(() => !initialSku?.endsWith("_monthly"));
  const [txFilter, setTxFilter] = useState<TxFilter>("all");
  const [creatingSku, setCreatingSku] = useState<string | null>(null);
  const [activeOrderCode, setActiveOrderCode] = useState<string | null>(null);
  const [activeOrderCache, setActiveOrderCache] = useState<PaymentOrder | null>(null);
  const [simulating, setSimulating] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [checkingNow, setCheckingNow] = useState(false);
  const [copiedField, setCopiedField] = useState<"account" | "content" | null>(null);
  const [clockMs, setClockMs] = useState(() => Date.now());
  const [orderError, setOrderError] = useState<string | null>(null);
  const [refundOrder, setRefundOrder] = useState<PaymentOrder | null>(null);
  const [refundReason, setRefundReason] = useState("");
  const [refundBank, setRefundBank] = useState("");
  const [refundAcctNo, setRefundAcctNo] = useState("");
  const [refundAcctName, setRefundAcctName] = useState("");
  const [refundBusy, setRefundBusy] = useState(false);
  const [refundError, setRefundError] = useState<string | null>(null);
  const autoOpenedSku = useRef<string | null>(null);
  const handledPayosReturn = useRef<number | null>(null);
  const autoSyncedPending = useRef<Set<string>>(new Set());

  const catalogQuery = useQuery({
    queryKey: ["billing-catalog"],
    queryFn: api.billingCatalog,
    staleTime: 60_000,
  });

  const ordersQuery = useQuery({
    queryKey: ["billing-orders"],
    queryFn: () => api.listBillingOrders(20),
    staleTime: 10_000,
  });

  const txQuery = useQuery({
    queryKey: ["billing-transactions"],
    queryFn: () => api.listWalletTransactions(40),
    staleTime: 10_000,
  });

  const liveOrderQuery = useQuery({
    queryKey: ["billing-order-live", activeOrderCode],
    queryFn: () => api.getBillingOrder(activeOrderCode!),
    enabled: Boolean(activeOrderCode),
    refetchInterval: (q) => (q.state.data?.status === "pending" ? 3000 : false),
  });

  const activeOrder = liveOrderQuery.data ?? activeOrderCache;

  // Live 1-second countdown while checkout modal is open and pending
  useEffect(() => {
    if (!activeOrder || activeOrder.status !== "pending") return;
    const id = window.setInterval(() => setClockMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [activeOrder]);

  // Refresh wallet & history automatically when a live webhook settles the active order
  const prevOrderStatus = useRef<string | null>(null);
  useEffect(() => {
    const status = liveOrderQuery.data?.status ?? null;
    if (prevOrderStatus.current === "pending" && status === "paid") {
      void qc.invalidateQueries({ queryKey: ["usage-me"] });
      void qc.invalidateQueries({ queryKey: ["storage-me"] });
      void qc.invalidateQueries({ queryKey: ["shares-me"] });
      void qc.invalidateQueries({ queryKey: ["songscriptions"] });
      void qc.invalidateQueries({ queryKey: ["billing-orders"] });
      void qc.invalidateQueries({ queryKey: ["billing-transactions"] });
      const ord = liveOrderQuery.data;
      if (ord?.item_kind === "plan" && ord.plan_grant) {
        onNotify(`Đã kích hoạt gói ${labelPlan(ord.plan_grant, "marketing")} và cộng +${ord.credits_grant.toLocaleString("vi-VN")} credit!`);
      } else {
        onNotify("Thanh toán đã được xác nhận! Credit đã được cộng vào ví.");
      }
    }
    prevOrderStatus.current = status;
  }, [liveOrderQuery.data, qc, onNotify]);

  const currentPlanRank = PLAN_RANK[currentPlan] ?? 0;

  const startCheckout = useCallback(
    async (sku: string) => {
      const targetItem = catalogQuery.data?.items.find((item) => item.sku === sku);
      if (targetItem?.kind === "plan" && targetItem.plan) {
        const targetRank = PLAN_RANK[targetItem.plan] ?? 0;
        if (currentPlanRank > 0 && targetRank <= currentPlanRank) {
          const activeLabel = entitlements?.label ?? labelPlan(currentPlan, "marketing");
          onNotify(
            targetRank === currentPlanRank
              ? `Bạn đang sử dụng gói ${activeLabel}. Nếu cần thêm lượt xử lý, hãy chọn Nạp lẻ Credit.`
              : `Bạn đang sử dụng gói ${activeLabel} cao hơn, không thể đăng ký xuống gói thấp hơn.`,
          );
          return;
        }
      }
      setOrderError(null);
      setCreatingSku(sku);
      try {
        const order = await api.createBillingOrder(sku);
        setActiveOrderCache(order);
        setActiveOrderCode(order.order_code);
        void qc.invalidateQueries({ queryKey: ["billing-orders"] });
      } catch (err) {
        onNotify(err instanceof Error ? err.message : "Không thể tạo đơn thanh toán.");
      } finally {
        setCreatingSku(null);
      }
    },
    [catalogQuery.data, currentPlan, currentPlanRank, entitlements?.label, qc, onNotify],
  );

  // Auto-start checkout if navigated from /landing with ?tab=billing&sku=...
  useEffect(() => {
    if (!initialSku || autoOpenedSku.current === initialSku) return;
    if (!catalogQuery.data || !planLoaded) return;
    const match = catalogQuery.data.items.find((item) => item.sku === initialSku);
    if (!match) return;
    autoOpenedSku.current = initialSku;
    if (match.kind === "plan" && match.plan) {
      const targetRank = PLAN_RANK[match.plan] ?? 0;
      if (currentPlanRank > 0 && targetRank <= currentPlanRank) {
        const activeLabel = entitlements?.label ?? labelPlan(currentPlan, "marketing");
        onNotify(
          targetRank === currentPlanRank
            ? `Bạn đang sử dụng gói ${activeLabel}, không cần đăng ký lại.`
            : `Bạn đang sử dụng gói ${activeLabel} cao hơn gói đã chọn.`,
        );
        onClearInitialSku?.();
        return;
      }
    }
    const timer = window.setTimeout(() => {
      void startCheckout(initialSku);
      onClearInitialSku?.();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [
    initialSku,
    catalogQuery.data,
    planLoaded,
    currentPlan,
    currentPlanRank,
    entitlements?.label,
    startCheckout,
    onClearInitialSku,
    onNotify,
  ]);

  // Handle redirect back from PayOS checkout page (?tab=billing&payos=return&orderCode=...)
  useEffect(() => {
    if (!payosReturnOrderCode || handledPayosReturn.current === payosReturnOrderCode) return;
    handledPayosReturn.current = payosReturnOrderCode;
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const synced = await api.syncPayosOrder(payosReturnOrderCode);
          setActiveOrderCache(synced);
          setActiveOrderCode(synced.order_code);
          await Promise.all([
            qc.invalidateQueries({ queryKey: ["usage-me"] }),
            qc.invalidateQueries({ queryKey: ["storage-me"] }),
            qc.invalidateQueries({ queryKey: ["shares-me"] }),
            qc.invalidateQueries({ queryKey: ["songscriptions"] }),
            qc.invalidateQueries({ queryKey: ["billing-orders"] }),
            qc.invalidateQueries({ queryKey: ["billing-transactions"] }),
          ]);
          if (synced.status === "paid") {
            const planNote =
              synced.item_kind === "plan" && synced.plan_grant
                ? ` Đã mở khóa gói ${labelPlan(synced.plan_grant, "marketing")}.`
                : "";
            onNotify(`Thanh toán PayOS thành công! Đã cộng +${synced.credits_grant.toLocaleString("vi-VN")} credit.${planNote}`);
          } else if (payosReturnAction === "cancel" || synced.status === "cancelled") {
            onNotify("Bạn đã hủy thanh toán trên PayOS.");
          }
        } catch {
          if (payosReturnAction === "cancel") {
            onNotify("Bạn đã hủy phiên thanh toán PayOS.");
          }
        } finally {
          onClearPayosReturn?.();
        }
      })();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [payosReturnOrderCode, payosReturnAction, qc, onNotify, onClearPayosReturn]);

  const handleCheckNow = async () => {
    if (!activeOrder || checkingNow) return;
    setCheckingNow(true);
    setOrderError(null);
    try {
      const latest = await api.getBillingOrder(activeOrder.order_code);
      setActiveOrderCache(latest);
      if (latest.status === "paid") {
        await Promise.all([
          qc.invalidateQueries({ queryKey: ["usage-me"] }),
          qc.invalidateQueries({ queryKey: ["storage-me"] }),
          qc.invalidateQueries({ queryKey: ["shares-me"] }),
          qc.invalidateQueries({ queryKey: ["songscriptions"] }),
          qc.invalidateQueries({ queryKey: ["billing-orders"] }),
          qc.invalidateQueries({ queryKey: ["billing-transactions"] }),
        ]);
        const planNote =
          latest.item_kind === "plan" && latest.plan_grant
            ? ` Đã mở khóa gói ${labelPlan(latest.plan_grant, "marketing")}.`
            : "";
        onNotify(`Thanh toán đã được xác nhận! Đã cộng +${latest.credits_grant.toLocaleString("vi-VN")} credit.${planNote}`);
      } else {
        onNotify("Chưa ghi nhận chuyển khoản mới. Hệ thống vẫn đang tự kiểm tra mỗi 3 giây.");
      }
    } catch (err) {
      setOrderError(err instanceof Error ? err.message : "Không thể kiểm tra trạng thái đơn hàng.");
    } finally {
      setCheckingNow(false);
    }
  };

  const handleCopy = async (text: string, field: "account" | "content") => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedField(field);
      window.setTimeout(() => {
        setCopiedField((cur) => (cur === field ? null : cur));
      }, 2000);
    } catch {
      onNotify(`Sao chép thủ công: ${text}`);
    }
  };

  const handleSimulatePaid = async () => {
    if (!activeOrder) return;
    setSimulating(true);
    setOrderError(null);
    try {
      const res = await api.simulateBillingOrderPaid(activeOrder.order_code);
      setActiveOrderCache(res.order);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
        qc.invalidateQueries({ queryKey: ["storage-me"] }),
        qc.invalidateQueries({ queryKey: ["shares-me"] }),
        qc.invalidateQueries({ queryKey: ["songscriptions"] }),
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
        qc.invalidateQueries({ queryKey: ["billing-transactions"] }),
        qc.invalidateQueries({ queryKey: ["billing-order-live", activeOrder.order_code] }),
      ]);
      const planNote =
        res.order.item_kind === "plan" && res.order.plan_grant
          ? ` Đã kích hoạt gói ${labelPlan(res.order.plan_grant, "marketing")}!`
          : "";
      onNotify(`Đã cộng +${res.order.credits_grant.toLocaleString("vi-VN")} credit vào ví của bạn!${planNote}`);
    } catch (err) {
      setOrderError(err instanceof Error ? err.message : "Không thể xác nhận thanh toán.");
    } finally {
      setSimulating(false);
    }
  };

  const handleCancelOrder = async () => {
    if (!activeOrder) return;
    setCancelling(true);
    setOrderError(null);
    try {
      const res = await api.cancelBillingOrder(activeOrder.order_code);
      setActiveOrderCache(res);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
        qc.invalidateQueries({ queryKey: ["billing-order-live", activeOrder.order_code] }),
      ]);
      onNotify("Đã hủy đơn thanh toán.");
    } catch (err) {
      setOrderError(err instanceof Error ? err.message : "Không thể hủy đơn hàng.");
    } finally {
      setCancelling(false);
    }
  };

  const openRefundModal = (ord: PaymentOrder) => {
    setRefundOrder(ord);
    setRefundReason("");
    setRefundError(null);
  };

  const handleSubmitRefund = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!refundOrder || refundBusy) return;
    if (refundReason.trim().length < 5) {
      setRefundError("Vui lòng nhập lý do hoàn tiền (tối thiểu 5 ký tự).");
      return;
    }
    if (!refundBank.trim() || !refundAcctNo.trim() || !refundAcctName.trim()) {
      setRefundError("Vui lòng điền đầy đủ Ngân hàng, Số tài khoản và Tên chủ tài khoản nhận tiền hoàn.");
      return;
    }
    setRefundBusy(true);
    setRefundError(null);
    try {
      await api.createRefundRequest(refundOrder.order_code, {
        reason: refundReason.trim(),
        bank_name: refundBank.trim(),
        bank_account_no: refundAcctNo.trim(),
        bank_account_name: refundAcctName.trim(),
      });
      await qc.invalidateQueries({ queryKey: ["billing-orders"] });
      setRefundOrder(null);
      setRefundReason("");
      onNotify("Đã gửi yêu cầu hoàn tiền! Email xác nhận đã được gửi tới hộp thư của bạn.");
    } catch (err) {
      setRefundError(err instanceof Error ? err.message : "Không thể gửi yêu cầu hoàn tiền.");
    } finally {
      setRefundBusy(false);
    }
  };

  const items = useMemo(() => catalogQuery.data?.items ?? [], [catalogQuery.data?.items]);
  const gateway = catalogQuery.data?.gateway;
  const pricing = catalogQuery.data?.credit_pricing;
  const unitMin = pricing?.tier_unit_min ?? 4;

  const proSku = yearly ? "pro_yearly" : "pro_monthly";
  const academySku = yearly ? "academy_yearly" : "academy_monthly";
  const proItem = items.find((i) => i.sku === proSku);
  const academyItem = items.find((i) => i.sku === academySku);
  const creditPacks = useMemo(() => items.filter((i) => i.kind === "pack"), [items]);

  const transactions: WalletTransaction[] = useMemo(
    () => txQuery.data?.transactions ?? [],
    [txQuery.data?.transactions],
  );
  const filteredTx = useMemo(() => {
    if (txFilter === "credit") return transactions.filter((t) => t.credits_delta > 0);
    if (txFilter === "debit") return transactions.filter((t) => t.credits_delta < 0);
    return transactions;
  }, [transactions, txFilter]);

  const orders = ordersQuery.data?.orders ?? [];
  const pendingOrders = orders.filter((o) => o.status === "pending");

  // Quietly verify any pending PayOS order once when returning to /profile?tab=billing
  useEffect(() => {
    if (activeOrderCode) return;
    const pendingPayos = (ordersQuery.data?.orders ?? []).filter(
      (o) => o.status === "pending" && o.provider === "payos" && !autoSyncedPending.current.has(o.order_code),
    );
    if (pendingPayos.length === 0) return;
    const targets = pendingPayos.slice(0, 3);
    for (const o of targets) autoSyncedPending.current.add(o.order_code);
    let cancelled = false;
    void (async () => {
      let anySettled = false;
      let anyChanged = false;
      let settledOrder: PaymentOrder | null = null;
      for (const ord of targets) {
        try {
          const latest = await api.getBillingOrder(ord.order_code);
          if (latest.status !== ord.status) anyChanged = true;
          if (latest.status === "paid") {
            anySettled = true;
            settledOrder = latest;
          }
        } catch {
          // Ignore transient network errors
        }
      }
      if (cancelled || !anyChanged) return;
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["usage-me"] }),
        qc.invalidateQueries({ queryKey: ["storage-me"] }),
        qc.invalidateQueries({ queryKey: ["shares-me"] }),
        qc.invalidateQueries({ queryKey: ["songscriptions"] }),
        qc.invalidateQueries({ queryKey: ["billing-orders"] }),
        qc.invalidateQueries({ queryKey: ["billing-transactions"] }),
      ]);
      if (anySettled && settledOrder) {
        const planNote =
          settledOrder.item_kind === "plan" && settledOrder.plan_grant
            ? ` Đã kích hoạt gói ${labelPlan(settledOrder.plan_grant, "marketing")}!`
            : "";
        onNotify(
          `Đã xác nhận thanh toán đơn ${settledOrder.order_code}! Cộng +${settledOrder.credits_grant.toLocaleString("vi-VN")} credit.${planNote}`,
        );
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [ordersQuery.data?.orders, activeOrderCode, qc, onNotify]);
  const activePlanName = entitlements?.label ?? labelPlan(currentPlan, "marketing");
  const expiryLabel = formatDateOnly(entitlements?.plan_expires_at ?? planExpiresAt);
  const queueLabel = entitlements?.queue_label ?? (currentPlan === "academy" ? "Ưu tiên cao nhất" : currentPlan === "pro" ? "Ưu tiên cao" : "Tiêu chuẩn");
  const maxTakes = entitlements?.max_takes_per_batch ?? (currentPlan === "free" ? 2 : 3);
  const maxShares = entitlements ? entitlements.max_public_shares : currentPlan === "free" ? 3 : null;
  const maxSongscriptions = entitlements ? entitlements.max_songscriptions : currentPlan === "free" ? 2 : null;
  const storageQuotaMb = entitlements?.storage_quota_mb ?? (currentPlan === "academy" ? 10240 : currentPlan === "pro" ? 2048 : 500);
  const hasBatchFourLevels = entitlements?.batch_four_levels ?? currentPlan === "academy";

  const renderPlanCard = (
    planCode: "free" | "pro" | "academy",
    title: string,
    desc: string,
    monthlyDisplay: string,
    creditLine: string,
    item?: BillingCatalogItem,
    popular = false,
  ) => {
    const cardRank = PLAN_RANK[planCode] ?? 0;
    const isCurrent = currentPlan === planCode;
    const isIncluded = cardRank < currentPlanRank;
    const showPopular = popular && !isCurrent && !isIncluded;
    return (
      <article className={`pb-plan-card ${showPopular ? "is-popular" : ""} ${isCurrent ? "is-current" : ""}`}>
        {showPopular && <span className="pb-badge-top">Phổ biến nhất</span>}
        <div className="pb-plan-head">
          <div className="pb-plan-title-row">
            <h3>{title}</h3>
            {isCurrent && <span className="pb-current-pill">Gói hiện tại</span>}
          </div>
          <p>{desc}</p>
        </div>

        <div className="pb-price-row">
          <strong>{monthlyDisplay}</strong>
          <span>/ tháng</span>
        </div>
        <span className="pb-credit-tag">{creditLine}</span>

        <ul className="pb-feature-list">
          {(PLAN_FEATURES[planCode] ?? []).map((feat) => (
            <li key={feat}>
              <i className="pb-check" aria-hidden="true">✓</i>
              <span>{feat}</span>
            </li>
          ))}
        </ul>

        {isCurrent ? (
          <button type="button" className="profile-btn pb-btn-current" disabled>
            Gói hiện tại
          </button>
        ) : isIncluded || planCode === "free" ? (
          <button type="button" className="profile-btn" disabled>
            {planCode === "free" ? "Đã bao gồm" : `Đã bao gồm trong ${activePlanName}`}
          </button>
        ) : (
          <button
            type="button"
            className={`profile-btn ${showPopular || currentPlan === "pro" ? "profile-btn-primary" : ""}`}
            disabled={!item || creatingSku !== null}
            onClick={() => item && void startCheckout(item.sku)}
          >
            {creatingSku === item?.sku
              ? "Đang tạo mã QR…"
              : `Nâng cấp ${title} (${item ? formatVnd(item.amount_vnd) : ""})`}
          </button>
        )}
      </article>
    );
  };

  return (
    <div className="profile-stack">
      {/* Pending orders quick resume bar */}
      {pendingOrders.length > 0 && (
        <section className="pb-pending-bar" role="status">
          <div>
            <strong>Bạn có {pendingOrders.length} đơn đang chờ chuyển khoản</strong>
            <span>
              {pendingOrders[0].title} · {formatVnd(pendingOrders[0].amount_vnd)} · Mã{" "}
              <code className="pb-code">{pendingOrders[0].order_code}</code>
            </span>
          </div>
          <button
            type="button"
            className="profile-btn profile-btn-primary"
            onClick={() => {
              setActiveOrderCache(pendingOrders[0]);
              setActiveOrderCode(pendingOrders[0].order_code);
            }}
          >
            Mở mã VietQR
          </button>
        </section>
      )}

      {/* 1. Subscription Plans */}
      <article className="profile-surface">
        <div className="profile-surface-head pb-head-wrap">
          <div>
            <h2>Gói dịch vụ Harmony Auralis</h2>
            <p>
              Số dư hiện tại: <strong>{balance.toLocaleString("vi-VN")} credit</strong> · Đăng ký gói để mở khóa đầy đủ
              quyền lợi tính năng và nhận credit định kỳ.
            </p>
          </div>
          <div className="pb-cycle-toggle" role="group" aria-label="Chu kỳ gói dịch vụ">
            <button type="button" className={!yearly ? "active" : ""} onClick={() => setYearly(false)}>
              Theo tháng
            </button>
            <button type="button" className={yearly ? "active" : ""} onClick={() => setYearly(true)}>
              Theo năm <em>−20%</em>
            </button>
          </div>
        </div>

        {/* Active Plan & Enforced Entitlements Strip */}
        <div className="pb-entitlement-strip" role="region" aria-label="Quyền lợi gói hiện tại">
          <div className="pb-ent-head">
            <span className="pb-ent-plan-badge">Gói đang dùng: {activePlanName}</span>
            <span className="pb-ent-expiry">
              {expiryLabel
                ? `Hiệu lực đến ${expiryLabel} · Hết hạn vẫn giữ nguyên 100% số dư credit`
                : currentPlan === "free"
                  ? "Gói cơ bản · Nâng cấp để mở khóa ưu tiên hàng đợi & không giới hạn"
                  : "Quyền lợi gói đang kích hoạt đầy đủ"}
            </span>
          </div>
          <div className="pb-ent-pills">
            <span className={`pb-ent-pill ${entitlements?.priority_queue ? "is-unlocked" : ""}`}>
              Hàng đợi: <b>{queueLabel}</b>
            </span>
            <span className={`pb-ent-pill ${maxTakes >= 3 ? "is-unlocked" : ""}`}>
              Tạo cùng lúc: <b>{maxTakes} bản/lượt</b>
            </span>
            <span className={`pb-ent-pill ${maxShares === null ? "is-unlocked" : ""}`}>
              Link chia sẻ: <b>{maxShares === null ? "Không giới hạn" : `Tối đa ${maxShares}`}</b>
            </span>
            <span className={`pb-ent-pill ${maxSongscriptions === null ? "is-unlocked" : ""}`}>
              Songscription: <b>{maxSongscriptions === null ? "Không giới hạn" : `Tối đa ${maxSongscriptions} bài`}</b>
            </span>
            <span className={`pb-ent-pill ${storageQuotaMb > 500 ? "is-unlocked" : ""}`}>
              Lưu trữ: <b>{formatStorageQuota(storageQuotaMb)}</b>
            </span>
            <span className={`pb-ent-pill ${hasBatchFourLevels ? "is-unlocked" : ""}`}>
              Bộ học liệu 4 trình độ: <b>{hasBatchFourLevels ? "Đã mở (1 chạm)" : "Chỉ gói Học viện"}</b>
            </span>
          </div>
        </div>

        <div className="pb-plans-grid">
          {renderPlanCard(
            "free",
            "Miễn phí",
            "Dành cho người mới làm quen và tự luyện Piano tại nhà.",
            "0đ",
            "10 credit khởi đầu",
          )}
          {renderPlanCard(
            "pro",
            "Pro Studio",
            "Dành cho người chơi thường xuyên, ca sĩ cover và người sáng tạo nhạc.",
            yearly ? "119.000đ" : "149.000đ",
            yearly ? "2.400 credit / năm (200 credit/tháng)" : "200 credit mỗi tháng",
            proItem,
            true,
          )}
          {renderPlanCard(
            "academy",
            "Học viện",
            "Dành cho trung tâm âm nhạc, giảng viên và lớp học Piano.",
            yearly ? "550.000đ" : "690.000đ",
            yearly ? "14.400 credit / năm (1.200 credit/tháng)" : "1.200 credit mỗi tháng",
            academyItem,
          )}
        </div>
      </article>

      {/* 2. One-Time Credit Top-up Packs + Duration Pricing Table */}
      <section className="profile-grid-primary">
        <article className="profile-surface">
          <div className="profile-surface-head">
            <div>
              <h2>Nạp lẻ Credit</h2>
              <p>Mua thêm lượt xử lý linh hoạt · Credit cộng dồn và không bao giờ hết hạn</p>
            </div>
          </div>

          <div className="pb-pack-notice" role="note">
            <strong>Khác với đăng ký Gói dịch vụ:</strong> Nạp lẻ chỉ cộng thêm credit vào ví —{" "}
            <b>không thay đổi gói hiện tại</b> và <b>không mở khóa</b> quyền lợi riêng của gói Pro Studio / Học viện
            (ưu tiên hàng đợi, tạo 3 bản/lượt, không giới hạn chia sẻ &amp; Songscription, tạo bộ 4 trình độ 1 chạm).
          </div>

          <div className="pb-packs-list">
            {creditPacks.map((pack) => (
              <div key={pack.sku} className={`pb-pack-row ${pack.popular ? "is-popular" : ""}`}>
                <div className="pb-pack-info">
                  <div className="pb-pack-title">
                    <strong>{pack.title}</strong>
                    {pack.badge && <span className="pb-pack-badge">{pack.badge}</span>}
                  </div>
                  <small>{pack.subtitle}</small>
                </div>
                <div className="pb-pack-action">
                  <span className="pb-pack-price">{formatVnd(pack.amount_vnd)}</span>
                  <button
                    type="button"
                    className={`profile-btn ${pack.popular ? "profile-btn-primary" : ""}`}
                    disabled={creatingSku !== null}
                    onClick={() => void startCheckout(pack.sku)}
                  >
                    {creatingSku === pack.sku ? "Đang tạo…" : "Nạp ngay"}
                  </button>
                </div>
              </div>
            ))}
          </div>

          <p className="profile-footnote">
            {gateway?.payos_configured
              ? "Tích hợp cổng thanh toán VietQR PayOS 24/7 — quét mã hoặc mở trang PayOS, hệ thống tự động cộng credit ngay sau khi chuyển khoản."
              : gateway?.vietqr_configured
                ? `Hỗ trợ chuyển khoản nhanh VietQR 24/7 (${gateway.bank_id}) — tự động cộng credit sau vài giây.`
                : "Đang bật chế độ kiểm thử thanh toán Sandbox — bạn có thể tạo đơn VietQR và xác nhận thử trong 1 chạm."}
          </p>
        </article>

        {/* P1-02 Transparent Duration-Based Credit Schedule */}
        <article className="profile-surface">
          <div className="profile-surface-head">
            <div>
              <h2>Bảng tính Credit theo thời lượng</h2>
              <p>Minh bạch trước khi chạy — bài dài hơn tính theo từng bậc {unitMin} phút</p>
            </div>
          </div>

          <div className="profile-hairline-list">
            <div className="profile-hairline-row compact">
              <span className="profile-row-label">Tách nốt từ âm thanh / YouTube</span>
              <span className="profile-row-val">
                <b>{pricing?.costs.transcribe ?? 5} credit</b> / mỗi {unitMin} phút
              </span>
            </div>
            <div className="profile-hairline-row compact">
              <span className="profile-row-label">Tạo bản phối Piano mới</span>
              <span className="profile-row-val">
                <b>{pricing?.generate_per_take ?? 2} credit</b> / bản · mỗi {unitMin} phút
              </span>
            </div>
            <div className="profile-hairline-row compact">
              <span className="profile-row-label">Songscription tách lời &amp; karaoke</span>
              <span className="profile-row-val">
                <b>{pricing?.costs.songscription ?? 4} credit</b> / mỗi {unitMin} phút
              </span>
            </div>
            <div className="profile-hairline-row compact">
              <span className="profile-row-label">Xuất bản nhạc AI nâng cao</span>
              <span className="profile-row-val">
                <b>{pricing?.costs.score ?? 2} credit</b> / mỗi {unitMin} phút
              </span>
            </div>
            <div className="profile-hairline-row compact">
              <span className="profile-row-label">Chuyển soạn 4 trình độ, Chỉnh nốt &amp; Bản nhạc tức thì</span>
              <span className="profile-row-val pb-free-val">Miễn phí (0 credit)</span>
            </div>
          </div>

          <p className="profile-footnote">
            Ví dụ: bài dài 3 phút 30 giây tính bậc 1x; bài dài 6 phút tính bậc 2x. Nếu tác vụ lỗi hoặc bạn bấm dừng,
            hệ thống hoàn lại 100% credit.
          </p>
        </article>
      </section>

      {/* 3. Wallet Transaction Ledger (`wallet_transactions`) */}
      <article className="profile-surface">
        <div className="profile-surface-head">
          <div>
            <h2>Lịch sử giao dịch Ví Credit</h2>
            <p>Đối soát đầy đủ mọi lần nạp gói, hoàn tiền tự động và sử dụng credit</p>
          </div>
          <div className="profile-inline-filter" role="group" aria-label="Lọc giao dịch ví">
            <button type="button" className={txFilter === "all" ? "active" : ""} onClick={() => setTxFilter("all")}>
              Tất cả ({transactions.length})
            </button>
            <button
              type="button"
              className={txFilter === "credit" ? "active" : ""}
              onClick={() => setTxFilter("credit")}
            >
              Nạp &amp; Hoàn
            </button>
            <button type="button" className={txFilter === "debit" ? "active" : ""} onClick={() => setTxFilter("debit")}>
              Sử dụng
            </button>
          </div>
        </div>

        {filteredTx.length > 0 ? (
          <div className="profile-hairline-list">
            {filteredTx.slice(0, 20).map((tx) => {
              const positive = tx.credits_delta > 0;
              return (
                <div key={tx.id} className="profile-hairline-row">
                  <div className="profile-feed-main">
                    <i className={`profile-status-dot ${positive ? "ok" : "warn"}`} />
                    <div className="profile-feed-copy">
                      <strong>{tx.note || TX_TYPE_LABELS[tx.tx_type] || tx.tx_type}</strong>
                      <span>
                        {TX_TYPE_LABELS[tx.tx_type] ?? tx.tx_type}
                        {tx.reference_id ? ` · ${tx.reference_id}` : ""}
                        {tx.amount_vnd > 0 ? ` · ${formatVnd(tx.amount_vnd)}` : ""} · {formatDateTime(tx.created_at)}
                      </span>
                    </div>
                  </div>
                  <div className="profile-feed-meta">
                    <b className={positive ? "pb-tx-plus" : "pb-tx-minus"}>
                      {positive ? `+${tx.credits_delta.toLocaleString("vi-VN")}` : tx.credits_delta.toLocaleString("vi-VN")}
                    </b>
                    <span className="pb-tx-bal">Còn {tx.balance_after.toLocaleString("vi-VN")}</span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="profile-muted-note">Chưa có giao dịch nào phù hợp với bộ lọc.</p>
        )}

        {orders.length > 0 && (
          <div className="pb-orders-sub">
            <h3>Đơn thanh toán gần đây</h3>
            <div className="profile-hairline-list">
              {orders.slice(0, 8).map((ord) => {
                const st = ORDER_STATUS_LABELS[ord.status] ?? { text: ord.status, tone: "muted" as const };
                return (
                  <div key={ord.order_code} className="profile-hairline-row compact">
                    <div className="profile-feed-copy">
                      <strong>
                        {ord.title} <code className="pb-code">{ord.order_code}</code>
                      </strong>
                      <span>
                        {formatVnd(ord.amount_vnd)} · +{ord.credits_grant.toLocaleString("vi-VN")} credit ·{" "}
                        {formatDateTime(ord.created_at)}
                        {ord.status === "refunded" && ord.refund_tx_ref ? ` · Mã hoàn ${ord.refund_tx_ref}` : ""}
                      </span>
                      {ord.status === "paid" && ord.refund_status === "rejected" && ord.refund_admin_note && (
                        <small className="pb-refund-inline-note">
                          Yêu cầu hoàn tiền trước chưa được duyệt: {ord.refund_admin_note}
                        </small>
                      )}
                    </div>
                    <div className="profile-feed-meta">
                      <em className={`pb-ord-status ${st.tone}`}>{st.text}</em>
                      {ord.status === "pending" && (
                        <button
                          type="button"
                          className="profile-text-btn"
                          onClick={() => {
                            setActiveOrderCache(ord);
                            setActiveOrderCode(ord.order_code);
                          }}
                        >
                          Thanh toán
                        </button>
                      )}
                      {ord.status === "paid" && ord.refund_status === "pending" && (
                        <em className="pb-ord-status warn">Đang chờ duyệt hoàn tiền</em>
                      )}
                      {ord.status === "paid" && ord.refund_status !== "pending" && (
                        <button
                          type="button"
                          className="profile-text-btn muted"
                          onClick={() => openRefundModal(ord)}
                        >
                          Yêu cầu hoàn tiền
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </article>

      {/* Clean, Trustworthy VietQR / PayOS Checkout Modal */}
      {activeOrder &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            className="pb-modal-backdrop"
            role="presentation"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) {
                setActiveOrderCode(null);
                setActiveOrderCache(null);
                setOrderError(null);
              }
            }}
          >
            <section className="pb-modal pb-chk-modal" role="dialog" aria-modal="true" aria-labelledby="pb-modal-title">
              <header className="pb-chk-head">
                <div className="pb-chk-title-group">
                  <h3 id="pb-modal-title">{activeOrder.title}</h3>
                  <p>
                    {activeOrder.item_kind === "plan" && activeOrder.plan_grant
                      ? `+${activeOrder.credits_grant.toLocaleString("vi-VN")} credit · Kích hoạt đầy đủ quyền lợi gói ${labelPlan(activeOrder.plan_grant, "marketing")}`
                      : `+${activeOrder.credits_grant.toLocaleString("vi-VN")} credit không hết hạn · Giữ nguyên gói hiện tại`}
                  </p>
                </div>
                <button
                  type="button"
                  className="pb-chk-close"
                  aria-label="Đóng cửa sổ thanh toán"
                  onClick={() => {
                    setActiveOrderCode(null);
                    setActiveOrderCache(null);
                    setOrderError(null);
                  }}
                >
                  ×
                </button>
              </header>

              {activeOrder.status === "paid" ? (
                <div className="pb-paid-box">
                  <div className="pb-paid-icon" aria-hidden="true">✓</div>
                  <h4>Thanh toán thành công!</h4>
                  <p>
                    {activeOrder.item_kind === "plan" && activeOrder.plan_grant ? (
                      <>
                        Đã kích hoạt gói{" "}
                        <strong>{labelPlan(activeOrder.plan_grant, "marketing")}</strong> và cộng{" "}
                        <strong>+{activeOrder.credits_grant.toLocaleString("vi-VN")} credit</strong> vào ví của bạn (
                        {formatVnd(activeOrder.amount_vnd)}).
                      </>
                    ) : (
                      <>
                        Đã cộng <strong>+{activeOrder.credits_grant.toLocaleString("vi-VN")} credit</strong> vào ví của
                        bạn ({formatVnd(activeOrder.amount_vnd)}). Gói dịch vụ hiện tại được giữ nguyên.
                      </>
                    )}
                  </p>
                  <button
                    type="button"
                    className="profile-btn profile-btn-primary pb-chk-primary-btn"
                    onClick={() => {
                      setActiveOrderCode(null);
                      setActiveOrderCache(null);
                    }}
                  >
                    Hoàn tất
                  </button>
                </div>
              ) : (
                <div className="pb-chk-body">
                  {/* Amount & Live Status */}
                  <div className="pb-chk-summary">
                    <strong className="pb-chk-amount">{formatVnd(activeOrder.amount_vnd)}</strong>
                    <span className={`pb-chk-status ${activeOrder.status === "pending" ? "is-pending" : "is-muted"}`}>
                      <i className="pb-chk-dot" aria-hidden="true" />
                      {activeOrder.status === "pending"
                        ? `Chờ thanh toán${formatCountdown(activeOrder.expires_at, clockMs) ? ` · ${formatCountdown(activeOrder.expires_at, clockMs)}` : ""}`
                        : "Đơn đã hủy"}
                    </span>
                  </div>

                  {/* Crisp Centerpiece QR Stage */}
                  <div className="pb-chk-qr-stage">
                    {activeOrder.qr_url ? (
                      <div className="pb-chk-qr-card">
                        <img
                          src={toCleanVietQrUrl(activeOrder.qr_url)}
                          alt={`Mã VietQR cho đơn ${activeOrder.order_code}`}
                        />
                        <div className="pb-chk-bank-line">
                          <strong>{activeOrder.bank_id || "VietQR"}</strong>
                          <span>·</span>
                          <span>{activeOrder.account_name}</span>
                        </div>
                      </div>
                    ) : (
                      <SandboxQrGraphic code={activeOrder.order_code} />
                    )}
                    <span className="pb-chk-scan-hint">Quét bằng ứng dụng Ngân hàng bất kỳ (VietQR 24/7)</span>
                  </div>

                  {/* Minimal 2-Line Copyable Transfer Info */}
                  <div className="pb-chk-copy-box">
                    <div className="pb-chk-copy-row">
                      <span>Số tài khoản</span>
                      <div className="pb-copy-line">
                        <code className="pb-code">{activeOrder.account_no}</code>
                        <button
                          type="button"
                          className={`pb-copy-btn ${copiedField === "account" ? "copied" : ""}`}
                          onClick={() => void handleCopy(activeOrder.account_no || "", "account")}
                        >
                          {copiedField === "account" ? "✓ Đã chép" : "Chép"}
                        </button>
                      </div>
                    </div>
                    <div className="pb-chk-copy-row">
                      <span>Nội dung CK</span>
                      <div className="pb-copy-line">
                        <code className="pb-code strong">{activeOrder.transfer_content}</code>
                        <button
                          type="button"
                          className={`pb-copy-btn ${copiedField === "content" ? "copied" : ""}`}
                          onClick={() => void handleCopy(activeOrder.transfer_content, "content")}
                        >
                          {copiedField === "content" ? "✓ Đã chép" : "Chép"}
                        </button>
                      </div>
                    </div>
                  </div>

                  {orderError && (
                    <div className="pb-modal-error" role="alert">
                      {orderError}
                    </div>
                  )}

                  {/* Single Primary Action + Quiet Secondary Links */}
                  <div className="pb-chk-actions">
                    {activeOrder.checkout_url && activeOrder.status === "pending" && (
                      <a
                        href={activeOrder.checkout_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="profile-btn profile-btn-primary pb-link-btn pb-chk-primary-btn"
                      >
                        Mở cổng thanh toán PayOS ↗
                      </a>
                    )}

                    {activeOrder.sandbox_enabled && activeOrder.status === "pending" && (
                      <button
                        type="button"
                        className="profile-btn profile-btn-primary pb-chk-primary-btn"
                        disabled={simulating || cancelling}
                        onClick={() => void handleSimulatePaid()}
                      >
                        {simulating ? "Đang xác nhận…" : "Mô phỏng thanh toán thành công (Sandbox)"}
                      </button>
                    )}

                    {activeOrder.status === "pending" && (
                      <div className="pb-chk-secondary-row">
                        {activeOrder.provider === "payos" && (
                          <>
                            <button
                              type="button"
                              className="profile-text-btn"
                              disabled={checkingNow || cancelling}
                              onClick={() => void handleCheckNow()}
                            >
                              {checkingNow ? "Đang kiểm tra…" : "Kiểm tra giao dịch"}
                            </button>
                            <span className="pb-chk-sep" aria-hidden="true">·</span>
                          </>
                        )}
                        <button
                          type="button"
                          className="profile-text-btn muted"
                          disabled={simulating || cancelling || checkingNow}
                          onClick={() => void handleCancelOrder()}
                        >
                          {cancelling ? "Đang hủy…" : "Hủy đơn hàng"}
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Trust Footer */}
                  <footer className="pb-chk-trust">
                    <LockShieldIcon />
                    <span>
                      {activeOrder.provider === "payos"
                        ? "Thanh toán an toàn qua PayOS · Tự động cộng credit 24/7"
                        : "Kết nối VietQR bảo mật · Tự động hoàn credit nếu gặp sự cố"}
                    </span>
                  </footer>
                </div>
              )}
            </section>
          </div>,
          document.body,
        )}

      {/* User Refund Request Modal */}
      {refundOrder &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            className="pb-modal-backdrop"
            role="presentation"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !refundBusy) {
                setRefundOrder(null);
                setRefundError(null);
              }
            }}
          >
            <section className="pb-modal pb-chk-modal" role="dialog" aria-modal="true" aria-labelledby="pb-refund-title">
              <header className="pb-chk-head">
                <div className="pb-chk-title-group">
                  <h3 id="pb-refund-title">Yêu cầu hoàn tiền</h3>
                  <p>
                    {refundOrder.title} · <code className="pb-code">{refundOrder.order_code}</code> ·{" "}
                    <strong>{formatVnd(refundOrder.amount_vnd)}</strong>
                  </p>
                </div>
                <button
                  type="button"
                  className="pb-chk-close"
                  aria-label="Đóng cửa sổ yêu cầu hoàn tiền"
                  disabled={refundBusy}
                  onClick={() => {
                    setRefundOrder(null);
                    setRefundError(null);
                  }}
                >
                  ×
                </button>
              </header>

              <form className="pb-refund-form" onSubmit={(e) => void handleSubmitRefund(e)}>
                <div className="pb-refund-field">
                  <label htmlFor="pb-rf-reason">Lý do hoàn tiền</label>
                  <div className="pb-refund-chips">
                    {REFUND_QUICK_REASONS.map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        className={`pb-refund-chip ${refundReason === preset ? "active" : ""}`}
                        onClick={() => setRefundReason(preset)}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                  <textarea
                    id="pb-rf-reason"
                    className="profile-input pb-refund-textarea"
                    rows={3}
                    value={refundReason}
                    onChange={(e) => setRefundReason(e.target.value)}
                    placeholder="Mô tả ngắn lý do nạp nhầm để Quản trị viên kiểm tra nhanh..."
                  />
                </div>

                <div className="pb-refund-grid">
                  <div className="pb-refund-field">
                    <label htmlFor="pb-rf-bank">Ngân hàng nhận hoàn</label>
                    <input
                      id="pb-rf-bank"
                      className="profile-input"
                      type="text"
                      value={refundBank}
                      onChange={(e) => setRefundBank(e.target.value)}
                      placeholder="VD: BIDV, MBBank, Vietcombank"
                    />
                  </div>
                  <div className="pb-refund-field">
                    <label htmlFor="pb-rf-acct">Số tài khoản</label>
                    <input
                      id="pb-rf-acct"
                      className="profile-input"
                      type="text"
                      value={refundAcctNo}
                      onChange={(e) => setRefundAcctNo(e.target.value)}
                      placeholder="Nhập số tài khoản nhận tiền"
                    />
                  </div>
                </div>

                <div className="pb-refund-field">
                  <label htmlFor="pb-rf-owner">Tên chủ tài khoản</label>
                  <input
                    id="pb-rf-owner"
                    className="profile-input"
                    type="text"
                    value={refundAcctName}
                    onChange={(e) => setRefundAcctName(e.target.value)}
                    placeholder="VD: NGUYEN VAN A"
                  />
                </div>

                <p className="pb-refund-hint">
                  Quản trị viên sẽ kiểm tra số dư credit chưa dùng của đơn hàng ({refundOrder.credits_grant.toLocaleString("vi-VN")} credit),
                  thực hiện chuyển khoản hoàn tiền và gửi biên lai thông báo qua email.
                </p>

                {refundError && (
                  <div className="pb-modal-error" role="alert">
                    {refundError}
                  </div>
                )}

                <div className="pb-chk-actions">
                  <button
                    type="submit"
                    className="profile-btn profile-btn-primary pb-chk-primary-btn"
                    disabled={refundBusy}
                  >
                    {refundBusy ? "Đang gửi yêu cầu…" : "Gửi yêu cầu hoàn tiền"}
                  </button>
                  <div className="pb-chk-secondary-row">
                    <button
                      type="button"
                      className="profile-text-btn muted"
                      disabled={refundBusy}
                      onClick={() => {
                        setRefundOrder(null);
                        setRefundError(null);
                      }}
                    >
                      Đóng
                    </button>
                  </div>
                </div>
              </form>
            </section>
          </div>,
          document.body,
        )}
    </div>
  );
}
