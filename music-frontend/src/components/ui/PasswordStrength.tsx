import { Fragment } from "react";
import "./password-strength.css";

const SPECIAL_RE = /[!@#$%^&*()_+=[\]{};:'"<,.>/?|\\]/;

export interface PasswordChecks {
  length: boolean;
  upper: boolean;
  lower: boolean;
  digit: boolean;
  special: boolean;
}

export const PASSWORD_RULES = [
  { key: "length", label: "8+ ký tự", test: (value: string) => value.length >= 8 },
  { key: "upper", label: "chữ hoa", test: (value: string) => /[A-Z]/.test(value) },
  { key: "lower", label: "chữ thường", test: (value: string) => /[a-z]/.test(value) },
  { key: "digit", label: "số", test: (value: string) => /[0-9]/.test(value) },
  { key: "special", label: "ký tự đặc biệt", test: (value: string) => SPECIAL_RE.test(value) },
] as const;

export function evaluatePasswordStrength(password: string): {
  checks: PasswordChecks;
  score: number;
} {
  const checks: PasswordChecks = {
    length: password.length >= 8,
    upper: /[A-Z]/.test(password),
    lower: /[a-z]/.test(password),
    digit: /[0-9]/.test(password),
    special: SPECIAL_RE.test(password),
  };
  const score = Object.values(checks).filter(Boolean).length;
  return { checks, score };
}

export function validateStrongPassword(password: string): string | null {
  if (password.length < 8) return "Mật khẩu cần ít nhất 8 ký tự.";
  if (!/[A-Z]/.test(password)) return "Mật khẩu cần có ít nhất 1 chữ in hoa (A–Z).";
  if (!/[a-z]/.test(password)) return "Mật khẩu cần có ít nhất 1 chữ thường (a–z).";
  if (!/[0-9]/.test(password)) return "Mật khẩu cần có ít nhất 1 chữ số (0–9).";
  if (!SPECIAL_RE.test(password)) {
    return "Mật khẩu cần có ít nhất 1 ký tự đặc biệt (!@#$%^&*...).";
  }
  return null;
}

export interface PasswordStrengthProps {
  password: string;
  showCriteria?: boolean;
  variant?: "auth" | "compact";
  className?: string;
}

export function PasswordStrength({
  password,
  showCriteria = false,
  variant = "auth",
  className = "",
}: PasswordStrengthProps) {
  const { checks, score } = evaluatePasswordStrength(password);
  const level = password ? Math.max(1, score) : 0;

  return (
    <div
      className={`ui-pw-meter variant-${variant} ${className}`.trim()}
      role="meter"
      aria-valuemin={0}
      aria-valuemax={5}
      aria-valuenow={score}
      aria-label="Độ mạnh mật khẩu"
    >
      <div className="ui-pw-track" aria-hidden="true">
        {PASSWORD_RULES.map((rule, index) => (
          <span
            key={rule.key}
            className={index < level ? `level-${level}` : ""}
          />
        ))}
      </div>
      {showCriteria && (
        <p className="ui-pw-criteria">
          {PASSWORD_RULES.map((rule, idx) => (
            <Fragment key={rule.key}>
              {idx > 0 ? " · " : null}
              <span className={checks[rule.key] ? "ok" : ""}>{rule.label}</span>
            </Fragment>
          ))}
        </p>
      )}
    </div>
  );
}

export default PasswordStrength;

