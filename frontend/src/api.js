import { createDemoClient } from './demo';
export const offline = import.meta.env.MODE === 'demo';
export const swagger = '/api/docs';

export function createClient(token, mode) {
  if (offline) return createDemoClient();
  return async (path, method = 'GET', body) => {
    const response = await fetch('/api' + path, {
      method,
      headers: { Authorization: 'Bearer ' + token, 'X-Pulse-Mode': mode, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail;
      throw new Error(response.status === 403 ? 'Проверьте ключ доступа' : detail || 'Ошибка API');
    }
    return data;
  };
}
