import type { FormEvent, Ref } from 'react';
import { FloatingField, type ContactKind } from '../components/fields';

export function RecoverScreen({ contact, busy, setContact, onSubmit, firstField }: {
  contact: string; contactKind?: ContactKind; busy?: boolean; setContact: (value: string) => void; setContactKind?: (kind: ContactKind) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void; firstField: Ref<HTMLInputElement>;
}) {
  return <form className="auth-form" onSubmit={onSubmit} noValidate>
    <FloatingField label="Email tài khoản" type="email" inputMode="email" autoComplete="email" value={contact} onChange={setContact} inputRef={firstField} required />
    <button className="auth-submit" type="submit" disabled={busy}>{busy ? 'Đang gửi mã…' : 'Gửi mã xác thực'}</button>
  </form>;
}
