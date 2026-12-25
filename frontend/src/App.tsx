import { useEffect, useState } from 'react';

import { AdvisorPage } from './AdvisorPage';
import { logoutRequest } from './api';
import { ApplicationPage } from './ApplicationPage';
import { clearSession, readSession, saveSession, subscribeSession } from './auth';
import { HomePage } from './HomePage';
import type { AuthSession } from './types';

function navigate(path: string) {
  window.history.pushState({}, '', path);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

function applyPath(target: { productId: string; planId: string; itemId: string }) {
  const params = new URLSearchParams({
    product_id: target.productId,
    plan_id: target.planId,
    item_id: target.itemId,
  });
  return `/apply?${params.toString()}`;
}

export default function App() {
  const [path, setPath] = useState(window.location.pathname);
  const [session, setSession] = useState<AuthSession | null>(() => readSession());

  useEffect(() => {
    const updatePath = () => setPath(window.location.pathname);
    window.addEventListener('popstate', updatePath);
    return () => window.removeEventListener('popstate', updatePath);
  }, []);

  useEffect(() => subscribeSession(setSession), []);

  function authenticated(nextSession: AuthSession) {
    saveSession(nextSession);
  }

  function logout() {
    void logoutRequest().catch(() => undefined);
    clearSession();
    if (path === '/advisor' || path === '/apply') navigate('/');
  }

  function sessionExpired() {
    clearSession();
    navigate('/');
  }

  if (path === '/advisor' && session) {
    return (
      <AdvisorPage
        session={session}
        onBack={() => navigate('/')}
        onSessionExpired={sessionExpired}
        onApplyProduct={(target) => navigate(applyPath(target))}
      />
    );
  }

  if (path === '/apply' && session) {
    return (
      <ApplicationPage
        session={session}
        onBack={() => navigate('/advisor')}
        onSessionExpired={sessionExpired}
      />
    );
  }

  return (
    <HomePage
      session={session}
      initialAuthOpen={path === '/advisor' || path === '/apply'}
      onAuthenticated={authenticated}
      onLogout={logout}
      onSessionExpired={sessionExpired}
      onConsult={() => navigate('/advisor')}
    />
  );
}
