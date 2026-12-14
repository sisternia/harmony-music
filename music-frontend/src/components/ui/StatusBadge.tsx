import type { ReactNode } from "react";
import type { SemanticTone } from "@/components/common/domainLabels";
import "./status-badge.css";

export interface StatusBadgeProps {
  tone?: SemanticTone;
  dot?: boolean;
  size?: "sm" | "md";
  className?: string;
  children: ReactNode;
}

export function StatusBadge({
  tone = "muted",
  dot = false,
  size = "md",
  className = "",
  children,
}: StatusBadgeProps) {
  return (
    <span className={`ui-status-badge tone-${tone} size-${size} ${className}`.trim()}>
      {dot && <i className="ui-status-badge-dot" aria-hidden="true" />}
      {children}
    </span>
  );
}

export default StatusBadge;

