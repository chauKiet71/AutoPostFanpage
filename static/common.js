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

// Upload thang tu trinh duyet len Cloudinary (signed upload). Tra ve secure_url.
async function uploadToCloudinary(file, kind, onProgress) {
  const sig = await api('POST', '/api/cloudinary/sign', { resource_type: kind });
  const fd = new FormData();
  fd.append('file', file);
  fd.append('api_key', sig.api_key);
  fd.append('signature', sig.signature);
  for (const [k, v] of Object.entries(sig.params)) fd.append(k, v);
  const result = await new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', sig.upload_url);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100)); };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (_) { /* bo qua */ }
      if (xhr.status === 200 && data.secure_url) resolve(data);
      else reject(new Error((data.error && data.error.message) || `Upload lỗi (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error('Mất kết nối khi upload'));
    xhr.send(fd);
  });
  return result.secure_url;
}
