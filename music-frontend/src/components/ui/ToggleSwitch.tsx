import "./toggle-switch.css";

export interface ToggleSwitchProps {
  checked: boolean;
  label: string;
  onToggle: () => void;
  disabled?: boolean;
  className?: string;
}

export function ToggleSwitch({
  checked,
  label,
  onToggle,
  disabled = false,
  className = "",
}: ToggleSwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={`ui-toggle-switch ${checked ? "on" : ""} ${className}`.trim()}
      onClick={onToggle}
    >
      <span className="ui-toggle-switch-knob" aria-hidden="true" />
    </button>
  );
}

export default ToggleSwitch;

