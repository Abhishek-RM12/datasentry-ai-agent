import React, { useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ToastProvider } from './components/ui/Toast';
import { AppShell } from './layouts/AppShell';
import { AuthPage } from './pages/AuthPage';
import { OverviewPage } from './pages/OverviewPage';
import { ClientsPage } from './pages/ClientsPage';
import { ReconciliationPage } from './pages/ReconciliationPage';
import { TransactionsPage } from './pages/TransactionsPage';
import { ExceptionsPage } from './pages/ExceptionsPage';
import { ReportsPage } from './pages/ReportsPage';
import { AuditTrailPage } from './pages/AuditTrailPage';
import { SettingsPage } from './pages/SettingsPage';
import { User } from './types';

function readStoredUser(): User | null {
  try {
    const token = localStorage.getItem('datasentry_token');
    const raw = localStorage.getItem('datasentry_user');
    if (!token || !raw) return null;
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export const App: React.FC = () => {
  const [user, setUser] = useState<User | null>(() => readStoredUser());

  const handleAuth = (token: string, nextUser: User) => {
    localStorage.setItem('datasentry_token', token);
    localStorage.setItem('datasentry_user', JSON.stringify(nextUser));
    setUser(nextUser);
  };

  const handleLogout = () => {
    localStorage.removeItem('datasentry_token');
    localStorage.removeItem('datasentry_user');
    setUser(null);
  };

  return (
    <ToastProvider>
      <BrowserRouter>
        <Routes>
          <Route
            path="/auth"
            element={user ? <Navigate to="/" replace /> : <AuthPage onAuthenticated={handleAuth} />}
          />
          <Route
            path="/"
            element={user ? <AppShell user={user} onLogout={handleLogout} /> : <Navigate to="/auth" replace />}
          >
            <Route index element={<OverviewPage />} />
            <Route path="clients" element={<ClientsPage />} />
            <Route path="reconciliation" element={<ReconciliationPage />} />
            <Route path="transactions" element={<TransactionsPage />} />
            <Route path="exceptions" element={<ExceptionsPage />} />
            <Route path="reports" element={<ReportsPage />} />
            <Route path="audit-trail" element={<AuditTrailPage />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>
          <Route path="*" element={<Navigate to={user ? '/' : '/auth'} replace />} />
        </Routes>
      </BrowserRouter>
    </ToastProvider>
  );
};

export default App;
