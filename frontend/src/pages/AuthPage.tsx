import React, { useState } from 'react';
import { ShieldCheck, ArrowRight, Info, Lock } from 'lucide-react';
import { api, extractErrorMessage } from '../services/api';
import { User } from '../types';

interface AuthPageProps {
  onAuthenticated: (token: string, user: User) => void;
}

type AuthView = 'login' | 'register' | 'forgot';

export const AuthPage: React.FC<AuthPageProps> = ({ onAuthenticated }) => {
  const [view, setView] = useState<AuthView>('login');
  const [email, setEmail] = useState('arjun.mehta@apexca.demo');
  const [password, setPassword] = useState('DemoCA2026!');
  const [fullName, setFullName] = useState('');
  const [firmName, setFirmName] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setLoading(true);
    try {
      if (view === 'login') {
        const res = await api.post('/auth/login', { email, password });
        onAuthenticated(res.data.access_token, res.data.user);
      } else if (view === 'register') {
        const res = await api.post('/auth/register', {
          email,
          password,
          full_name: fullName,
          firm_name: firmName,
        });
        onAuthenticated(res.data.access_token, res.data.user);
      } else {
        const res = await api.post('/auth/forgot-password', { email });
        setNotice(res.data.message);
      }
    } catch (err) {
      setError(extractErrorMessage(err, 'Authentication failed.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex flex-col justify-center py-10 px-4">
      <div className="max-w-md w-full mx-auto">
        <div className="flex items-center gap-2.5 mb-6 justify-center">
          <div className="w-9 h-9 rounded bg-[#2563EB] text-white flex items-center justify-center">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <div>
            <div className="text-[18px] font-semibold text-[#0F172A] leading-tight">DataSentry</div>
            <div className="text-[12px] text-[#64748B]">Autonomous Financial Reconciliation Workspace</div>
          </div>
        </div>

        <div className="bg-white border border-[#E2E8F0] rounded-md p-6">
          <div className="mb-5">
            <h1 className="text-[18px] font-semibold text-[#0F172A]">
              {view === 'login' && 'Sign in to firm workspace'}
              {view === 'register' && 'Create accountant workspace account'}
              {view === 'forgot' && 'Reset workspace password'}
            </h1>
            <p className="text-[13px] text-[#64748B] mt-1">
              {view === 'login' && 'Access client bank statements, cashbooks, and reconciliation audit trails.'}
              {view === 'register' && 'Register an associate or partner profile in this local instance.'}
              {view === 'forgot' && 'Enter your firm email to log a password reset request.'}
            </p>
          </div>

          <div className="mb-4 p-3 rounded bg-[#EFF6FF] border border-[#DBEAFE] space-y-2 text-[12px] text-[#1E40AF]">
            <div className="flex items-start gap-2.5">
              <Info className="w-4 h-4 shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold">Local Demo Auth Mode:</span> Pre-filled credentials connect to the synthetic CA firm environment (<span className="font-mono">arjun.mehta@apexca.demo</span>). Not for production custody.
              </div>
            </div>
            {view === 'login' && (
              <div className="flex flex-wrap gap-1.5 pl-6">
                {[
                  { label: 'Preparer', em: 'arjun.mehta@apexca.demo' },
                  { label: 'Approver', em: 'priya.nair@apexca.demo' },
                  { label: 'Applier', em: 'rohan.kapoor@apexca.demo' },
                  { label: 'Verifier', em: 'vikram.rao@apexca.demo' },
                  { label: 'Admin', em: 'admin@apexca.demo' },
                ].map((p) => (
                  <button
                    key={p.em}
                    type="button"
                    onClick={() => {
                      setEmail(p.em);
                      setPassword('DemoCA2026!');
                    }}
                    className={`px-2 py-0.5 rounded border text-[11px] font-medium transition-colors ${
                      email === p.em
                        ? 'bg-[#2563EB] text-white border-[#2563EB]'
                        : 'bg-white text-[#1E40AF] border-[#BFDBFE] hover:bg-[#DBEAFE]/50'
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            )}
          </div>

          {error && (
            <div className="mb-4 p-3 rounded bg-[#FEF2F2] border border-[#FECACA] text-[13px] text-[#B91C1C]">
              {error}
            </div>
          )}
          {notice && (
            <div className="mb-4 p-3 rounded bg-[#F0FDF4] border border-[#BBF7D0] text-[13px] text-[#15803D]">
              {notice}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {view === 'register' && (
              <>
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Full Name</label>
                  <input
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="e.g., Priya Sharma, CA"
                    className="w-full h-9 px-3 text-[13px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:ring-2 focus:ring-[#2563EB]/25 focus:border-[#2563EB]"
                  />
                </div>
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Firm / Practice Name</label>
                  <input
                    type="text"
                    required
                    value={firmName}
                    onChange={(e) => setFirmName(e.target.value)}
                    placeholder="e.g., Sterling & Co. LLP"
                    className="w-full h-9 px-3 text-[13px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:ring-2 focus:ring-[#2563EB]/25 focus:border-[#2563EB]"
                  />
                  <p className="text-[11px] text-[#64748B] mt-1">
                    Provisions an isolated firm workspace with you as <span className="font-medium text-[#0F172A]">Firm Administrator</span>. Team roles are assigned in Settings.
                  </p>
                </div>
              </>
            )}

            <div>
              <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Work Email</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full h-9 px-3 text-[13px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:ring-2 focus:ring-[#2563EB]/25 focus:border-[#2563EB]"
              />
            </div>

            {view !== 'forgot' && (
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="block text-[12px] font-medium text-[#0F172A]">Password</label>
                  {view === 'login' && (
                    <button
                      type="button"
                      onClick={() => {
                        setView('forgot');
                        setError('');
                        setNotice('');
                      }}
                      className="text-[12px] text-[#2563EB] hover:underline"
                    >
                      Forgot password?
                    </button>
                  )}
                </div>
                <input
                  type="password"
                  required
                  minLength={4}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full h-9 px-3 text-[13px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:ring-2 focus:ring-[#2563EB]/25 focus:border-[#2563EB]"
                />
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full h-9 bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-60 text-white text-[13px] font-medium rounded flex items-center justify-center gap-2 transition-colors"
            >
              <Lock className="w-3.5 h-3.5" />
              <span>
                {loading
                  ? 'Authenticating...'
                  : view === 'login'
                    ? 'Sign In to Workspace'
                    : view === 'register'
                      ? 'Create Account'
                      : 'Request Reset Instructions'}
              </span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </form>

          <div className="mt-5 pt-4 border-t border-[#E2E8F0] text-center text-[12px] text-[#64748B]">
            {view === 'login' ? (
              <>
                New associate at the firm?{' '}
                <button onClick={() => setView('register')} className="text-[#2563EB] font-medium hover:underline">
                  Create an account
                </button>
              </>
            ) : (
              <>
                Already have workspace access?{' '}
                <button onClick={() => setView('login')} className="text-[#2563EB] font-medium hover:underline">
                  Back to sign in
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
