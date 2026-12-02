// Goi API JSON kem CSRF token.
async function api(method, url, body) {
  const token = document.querySelector('meta[name="csrf-token"]').content;
  const resp = await fetch(url, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
    body: body == null ? undefined : JSON.stringify(body),
  });
  if (resp.status === 401) { location.href = '/login'; throw new Error('Chưa đăng nhập'); }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => x.msg).join('; ') : (d || `Lỗi ${resp.status}`));
  }
  return data;
}

// Nut trong danh sach (Huy / Dang lai): goi API roi bao HTMX tai lai danh sach.
async function postAction(method, url, body, confirmText) {
  if (confirmText && !confirm(confirmText)) return;
  try {
    await api(method, url, body);
    document.body.dispatchEvent(new Event('postsChanged'));
  } catch (e) {
    alert(e.message);
  }
}
