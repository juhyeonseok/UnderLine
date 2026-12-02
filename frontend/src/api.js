// Django API 호출을 한곳에 모은다.
// 변경 요청(POST)에는 Django가 내려준 CSRF 쿠키의 값을 X-CSRFToken 헤더로 함께 보낸다.

function csrfToken() {
  const item = document.cookie.split('; ').find((c) => c.startsWith('csrftoken='));
  return item ? decodeURIComponent(item.split('=')[1]) : '';
}

async function request(url, options = {}) {
  const res = await fetch(url, {
    credentials: 'same-origin',
    ...options,
    headers: { 'X-CSRFToken': csrfToken(), ...(options.headers || {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || '요청에 실패했습니다.');
  return body;
}

const postJson = (url, data) =>
  request(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });

export const api = {
  bootstrap: () => request('/api/bootstrap'),
  connect: (data) => postJson('/api/settings/connect', data),
  saveSettings: (data) => postJson('/api/settings', data),
  documents: () => request('/api/documents'),
  upload: (file) => {
    const form = new FormData();
    form.append('file', file);
    return request('/api/documents', { method: 'POST', body: form });
  },
  jobs: () => request('/api/jobs'),
  startJob: (data) => postJson('/api/jobs', data),
  job: (id) => request(`/api/jobs/${id}`),
  deleteJob: (id) => request(`/api/jobs/${id}`, { method: 'DELETE' }),
  progress: (id, since) => request(`/api/jobs/${id}/progress?since=${since}`),
  resultUrl: (id, download = false) => `/api/jobs/${id}/result${download ? '?download=1' : ''}`,
};
