'use dom';

import { useRef } from 'react';
import '../../styles/fonts.css';
import '../../styles/layout.css';
import AuthDialog, { type AuthStep } from '../../features/auth/screen/AuthDialog';

const STEP_TITLES: Record<AuthStep, string> = {
  login: 'Đăng nhập - Harmony Auralis',
  register: 'Đăng ký - Harmony Auralis',
  recover: 'Quên mật khẩu - Harmony Auralis',
  verify: 'Xác thực tài khoản - Harmony Auralis',
  reset: 'Đổi mật khẩu - Harmony Auralis',
};

export default function AuthDOM({ mode }: {
  mode: 'login' | 'register';
  dom?: import('expo/dom').DOMProps;
}) {
  const redirectTarget = useRef<string | null>(null);

  return (
    <div className="auth-page">
      <AuthDialog
        key={mode}
        open
        initialStep={mode}
        logo="/images/harmony-auralis-logo.png"
        onStepChange={(nextStep) => {
          if (typeof window !== 'undefined') {
            window.history.replaceState(null, '', `/auth?mode=${nextStep}`);
            document.title = STEP_TITLES[nextStep];
          }
        }}
        onAuthenticated={(session) => {
          redirectTarget.current = (session.role || '').toUpperCase() === 'ADMIN' ? '/admin' : '/studio';
        }}
        onClose={() => {
          if (redirectTarget.current) {
            window.location.href = redirectTarget.current;
            return;
          }
          if (typeof window !== 'undefined' && window.history.length > 1) {
            try {
              if (document.referrer && new URL(document.referrer).origin === window.location.origin) {
                window.history.back();
                return;
              }
            } catch {
              // Fall back to landing page
            }
          }
          window.location.href = '/';
        }}
      />
    </div>
  );
}
