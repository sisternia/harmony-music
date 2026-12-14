import { useId, useState, type ChangeEvent, type InputHTMLAttributes, type Ref } from 'react';
import { EyeIcon } from '@/components/ui/EyeIcon';

type FieldProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'value' | 'placeholder'> & {
  label: string;
  value: string;
  onChange: (value: string) => void;
  inputRef?: Ref<HTMLInputElement>;
};

export function FloatingField({ label, value, onChange, inputRef, type = 'text', ...props }: FieldProps) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const isPassword = type === 'password';
  const change = (event: ChangeEvent<HTMLInputElement>) => onChange(event.target.value);

  return <div className="auth-field">
    <input
      {...props}
      ref={inputRef}
      id={id}
      type={isPassword && visible ? 'text' : type}
      placeholder=" "
      value={value}
      onChange={change}
    />
    <label htmlFor={id}>{label}</label>
    {isPassword && <button
      type="button"
      className="auth-eye"
      onClick={() => setVisible(current => !current)}
      aria-label={visible ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'}
      aria-pressed={visible}
      title={visible ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'}
    >
      <EyeIcon visible={visible} size={20} strokeWidth={1.8} />
    </button>}
  </div>;
}

export type ContactKind = 'email' | 'phone';

export function ContactSelector({ value, onChange }: { value: ContactKind; onChange: (kind: ContactKind) => void }) {
  return <div className="auth-contact-selector" role="group" aria-label="Phương thức liên hệ">
    <button type="button" aria-pressed={value === 'email'} className={value === 'email' ? 'active' : ''} onClick={() => onChange('email')}>Email</button>
    <button type="button" aria-pressed={value === 'phone'} className={value === 'phone' ? 'active' : ''} onClick={() => onChange('phone')}>Số điện thoại</button>
  </div>;
}
