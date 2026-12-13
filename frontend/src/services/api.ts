import axios, { CanceledError } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
import { API_BASE_URL } from '../utils/constants';

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
});

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const config = error.config as (InternalAxiosRequestConfig & { busyRetries?: number }) | undefined;
    const requestId = error.response?.headers?.['x-request-id'];
    if (requestId) error.requestId = String(requestId);
    const busy = [429, 503].includes(error.response?.status);
    const after = String(error.response?.headers?.['retry-after'] || '');
    const seconds = Number(after);
    const retryAt = Date.parse(after);
    const retryAfterMs = after && Number.isFinite(seconds) ? Math.max(0, seconds * 1000) : Number.isFinite(retryAt) ? Math.max(0, retryAt - Date.now()) : null;
    if (busy && retryAfterMs != null) error.retryAfterMs = retryAfterMs;
    if (busy && config?.method?.toLowerCase() === 'get' && (config.busyRetries || 0) < 2 && !config.signal?.aborted) {
      config.busyRetries = (config.busyRetries || 0) + 1;
      const delay = Math.max(50, retryAfterMs ?? 250 * 2 ** (config.busyRetries - 1)) + Math.random() * 100;
      await new Promise<void>((resolve, reject) => {
        const signal = config.signal as AbortSignal | undefined;
        const timer = setTimeout(() => { signal?.removeEventListener('abort', abort); resolve(); }, delay);
        const abort = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); reject(new CanceledError()); };
        signal?.addEventListener('abort', abort, { once: true });
        if (signal?.aborted) abort();
      });
      return api.request(config);
    }
    if (busy) error.message = 'The server is busy. Please try again shortly.';
    return Promise.reject(error);
  }
);

export default api;
