'use dom';

import { useRef } from 'react';
import '../../styles/fonts.css';
import AuthDialog from '../../features/auth/screen/AuthDialog';

export default function AuthDOM({ mode }: {
  mode: 'login' | 'register';
  dom?: import('expo/dom').DOMProps;
}) {
  const redirectTarget = useRef<string>('/');

  return (
    <div className="auth-page">
      <AuthDialog
        key={mode}
        open
        initialStep={mode}
        logo="/images/harmony-auralis-logo.png"
        onAuthenticated={(session) => {
          redirectTarget.current = (session.role || '').toUpperCase() === 'ADMIN' ? '/admin' : '/';
        }}
        onClose={() => {
          window.location.href = redirectTarget.current;
        }}
      />
    </div>
  );
}
