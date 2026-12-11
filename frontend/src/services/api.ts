import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';

export const api = axios.create({
  baseURL: API_BASE,
  timeout: 90000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('datasentry_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (resp) => resp,
  (error) => {
    if (error.response?.status === 401 && !window.location.pathname.startsWith('/auth')) {
      localStorage.removeItem('datasentry_token');
      localStorage.removeItem('datasentry_user');
      window.location.href = '/auth';
    }
    return Promise.reject(error);
  },
);

export function extractErrorMessage(err: unknown, fallback = 'Request failed.'): string {
  if (axios.isAxiosError(err)) {
    const detail = err.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
    if (err.message) return err.message;
  }
  return fallback;
}

export function getStoredUser(): { role?: string; permissions?: string[]; id?: number; firm_id?: number } | null {
  try {
    const raw = localStorage.getItem('datasentry_user');
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export async function downloadReportFile(runId: number, format: 'csv' | 'xlsx' | 'pdf', filenameHint: string) {
  const response = await api.get(`/reports/${runId}/export`, {
    params: { format },
    responseType: 'blob',
  });
  const url = window.URL.createObjectURL(new Blob([response.data]));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${filenameHint}.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
