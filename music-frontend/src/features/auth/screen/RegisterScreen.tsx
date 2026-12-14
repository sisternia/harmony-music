import type { FormEvent, Ref } from 'react';
import { FloatingField, type ContactKind } from '../components/fields';
import { PasswordStrength } from '@/components/ui/PasswordStrength';

export function RegisterScreen({ contact, password, confirmation, busy, setContact, setPassword, setConfirmation, onSubmit, firstField }: {
  username?: string; contact: string; contactKind?: ContactKind; password: string; confirmation: string; busy?: boolean;
  setUsername?: (value: string) => void; setContact: (value: string) => void; setContactKind?: (kind: ContactKind) => void;
  setPassword: (value: string) => void; setConfirmation: (value: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void; firstField: Ref<HTMLInputElement>;
}) {
  return <form className="auth-form" onSubmit={onSubmit} noValidate>
    <FloatingField label="Email" type="email" inputMode="email" autoComplete="email" value={contact} onChange={setContact} inputRef={firstField} required />
    <FloatingField label="Mật khẩu" type="password" value={password} onChange={setPassword} autoComplete="new-password" required />
    <PasswordStrength password={password} />
    <FloatingField label="Xác nhận mật khẩu" type="password" value={confirmation} onChange={setConfirmation} autoComplete="new-password" required />
    <button className="auth-submit" type="submit" disabled={busy}>{busy ? 'Đang đăng ký…' : 'Đăng ký'}</button>
  </form>;
}
