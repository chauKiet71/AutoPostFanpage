// Form tao / sua bai: upload thang tu trinh duyet len Cloudinary (signed upload),
// keo tha sap xep anh, chon gio + fanpage, gui JSON sang /api/posts.
(() => {
  const D = JSON.parse(document.getElementById('form-data').textContent);
  const $ = (id) => document.getElementById(id);
  const form = $('post-form');
  const message = $('message');
  const counter = $('counter');
  const media = $('media');
  const fileInput = $('file-input');
  const dropzone = $('dropzone');
  const errorBox = $('error');
  const submitBtn = $('submit');
  const when = $('scheduled-at');
  const VIDEO_EXT = /\.(mp4|mov)$/i;

  // item: {key, kind: 'image'|'video', url, preview, progress (0..100|null), error}
  let items = [];
  let seq = 0;
  const newKey = () => `m${++seq}`;

  // ---------- Khoi tao ----------
  message.value = D.message || '';
  for (const url of D.images || []) items.push({ key: newKey(), kind: 'image', url, preview: thumb(url), progress: null });
  if (D.video_url) items.push({ key: newKey(), kind: 'video', url: D.video_url, preview: thumb(D.video_url, true), progress: null });

  const pad = (n) => String(n).padStart(2, '0');
  const fmt = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  when.min = D.now_local;
  if (D.scheduled_local) {
    when.value = D.scheduled_local;
  } else {
    const d = new Date(D.now_local); // gio VN cua server, xu ly nhu "gio tuong"
    d.setMinutes(Math.ceil((d.getMinutes() + 60) / 5) * 5, 0, 0);
    when.value = fmt(d);
  }
  document.querySelectorAll('input[name="when"]').forEach((r) =>
    r.addEventListener('change', () => { when.disabled = r.value === 'now' && r.checked; }));

  const updateCounter = () => { counter.textContent = `${message.value.length}/${message.maxLength}`; };
  message.addEventListener('input', updateCounter);
  updateCounter();

  // ---------- Hien thi media ----------
  function thumb(url, video = false) {
    if (!url || !url.includes('/upload/')) return url;
    const [head, tail] = url.split('/upload/');
    let t = `${head}/upload/c_fill,w_300,h_300,q_auto/${tail}`;
    if (video) t = t.replace(/\.[^./]+$/, '.jpg');
    return t;
  }

  function render() {
    media.innerHTML = '';
    for (const [i, it] of items.entries()) {
      const el = document.createElement('div');
      el.dataset.key = it.key;
      el.className = 'relative aspect-square rounded-xl overflow-hidden bg-slate-100 border border-slate-200 select-none'
        + (it.kind === 'image' ? ' cursor-move' : '');
      const isLocalVideo = it.kind === 'video' && it.preview && it.preview.startsWith('blob:');
      el.innerHTML = `
        ${isLocalVideo ? `<video src="${it.preview}" class="w-full h-full object-cover" muted></video>`
                       : `<img src="${it.preview || ''}" class="w-full h-full object-cover" alt="" draggable="false">`}
        ${it.kind === 'video' ? '<span class="absolute top-1 left-1 text-xs bg-black/60 text-white rounded px-1">🎬 video</span>'
                              : `<span class="absolute top-1 left-1 text-xs bg-black/60 text-white rounded px-1">${i + 1}</span>`}
        <button type="button" data-remove class="absolute top-1 right-1 w-6 h-6 rounded-full bg-black/60 text-white text-sm leading-6" title="Xóa">✕</button>
        <div data-progress class="absolute inset-x-0 bottom-0 h-1.5 bg-black/20 ${it.progress == null ? 'hidden' : ''}">
          <div class="h-full bg-blue-500 transition-all" style="width:${it.progress || 0}%"></div>
        </div>
        ${it.error ? `<div class="absolute inset-0 bg-red-600/80 text-white text-xs p-2 flex items-center text-center">${escapeHtml(it.error)}</div>` : ''}`;
      el.querySelector('[data-remove]').addEventListener('click', () => {
        items = items.filter((x) => x.key !== it.key);
        render();
      });
      media.appendChild(el);
    }
    const nImages = items.filter((x) => x.kind === 'image').length;
    $('order-hint').classList.toggle('hidden', nImages < 2);
  }

  function setProgress(key, pct) {
    const it = items.find((x) => x.key === key);
    if (!it) return;
    it.progress = pct;
    const bar = media.querySelector(`[data-key="${key}"] [data-progress]`);
    if (bar) { bar.classList.remove('hidden'); bar.firstElementChild.style.width = `${pct}%`; }
  }

  function escapeHtml(s) {
    return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function showError(msg) {
    errorBox.textContent = msg;
    errorBox.classList.toggle('hidden', !msg);
    if (msg) errorBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  // Keo tha doi thu tu anh.
  window.addEventListener('load', () => {
    if (!window.Sortable) return;
    Sortable.create(media, {
      animation: 150,
      filter: '[data-remove]',
      preventOnFilter: false,
      onEnd: () => {
        const order = [...media.children].map((el) => el.dataset.key);
        items.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
        render();
      },
    });
  });

  // ---------- Them file ----------
  function addFiles(fileList) {
    showError('');
    const files = [...fileList];
    const videos = files.filter((f) => f.type.startsWith('video/') || VIDEO_EXT.test(f.name));
    const images = files.filter((f) => !videos.includes(f) && f.type.startsWith('image/'));
    if (videos.length + images.length !== files.length) return showError('Chỉ nhận file ảnh hoặc video MP4/MOV.');
    const hasVideo = items.some((x) => x.kind === 'video');
    const nImages = items.filter((x) => x.kind === 'image').length;

    if (videos.length) {
      if (!D.video_enabled) return showError('Đăng video đang tắt.');
      if (videos.length > 1 || images.length || items.length) return showError('Mỗi bài chỉ 1 video và không trộn với ảnh. Xóa media hiện có trước.');
      const v = videos[0];
      if (!VIDEO_EXT.test(v.name) && !['video/mp4', 'video/quicktime'].includes(v.type)) return showError('Video phải là MP4 hoặc MOV.');
      if (v.size > D.max_video_mb * 1024 * 1024) return showError(`Video quá lớn (${(v.size / 1048576).toFixed(0)}MB). Tối đa ${D.max_video_mb}MB.`);
      startUpload(v, 'video');
    } else {
      if (hasVideo) return showError('Bài đã có video, không thêm ảnh được.');
      if (nImages + images.length > D.max_photos) return showError(`Tối đa ${D.max_photos} ảnh mỗi bài.`);
      images.forEach((f) => startUpload(f, 'image'));
    }
    render();
  }

  function startUpload(file, kind) {
    const it = { key: newKey(), kind, url: null, preview: URL.createObjectURL(file), progress: 0, error: null, uploading: true };
    items.push(it);
    upload(file, it).catch((e) => { it.error = e.message; }).finally(() => { it.uploading = false; render(); });
  }

  async function upload(file, it) {
    const sig = await api('POST', '/api/cloudinary/sign', { resource_type: it.kind });
    const fd = new FormData();
    fd.append('file', file);
    fd.append('api_key', sig.api_key);
    fd.append('signature', sig.signature);
    for (const [k, v] of Object.entries(sig.params)) fd.append(k, v);
    const result = await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', sig.upload_url);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) setProgress(it.key, Math.round((e.loaded / e.total) * 100)); };
      xhr.onload = () => {
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch (_) { /* bo qua */ }
        if (xhr.status === 200 && data.secure_url) resolve(data);
        else reject(new Error((data.error && data.error.message) || `Upload lỗi (${xhr.status})`));
      };
      xhr.onerror = () => reject(new Error('Mất kết nối khi upload'));
      xhr.send(fd);
    });
    it.url = result.secure_url;
    it.progress = null;
  }

  fileInput.addEventListener('change', () => { addFiles(fileInput.files); fileInput.value = ''; });
  ['dragenter', 'dragover'].forEach((ev) => dropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    dropzone.classList.add('border-blue-500', 'bg-blue-50');
  }));
  ['dragleave', 'drop'].forEach((ev) => dropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    dropzone.classList.remove('border-blue-500', 'bg-blue-50');
  }));
  dropzone.addEventListener('drop', (e) => addFiles(e.dataTransfer.files));

  // ---------- Gui ----------
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    showError('');
    if (items.some((x) => x.uploading)) return showError('Đang upload, vui lòng đợi xong.');
    if (items.some((x) => x.error)) return showError('Có file upload lỗi: xóa file đó (nút ✕) rồi thử lại.');
    const pageIds = [...document.querySelectorAll('input[name="page"]:checked')].map((x) => x.value);
    const postNow = document.querySelector('input[name="when"]:checked').value === 'now';
    const body = {
      message: message.value,
      images: items.filter((x) => x.kind === 'image').map((x) => x.url),
      video_url: (items.find((x) => x.kind === 'video') || {}).url || null,
      page_ids: pageIds,
      scheduled_at: postNow ? null : when.value,
      post_now: postNow,
    };
    if (!body.message.trim() && !body.images.length && !body.video_url) return showError('Bài cần có nội dung hoặc ảnh/video.');
    if (!pageIds.length) return showError('Chọn ít nhất 1 fanpage.');
    if (!postNow && !when.value) return showError('Chọn thời gian đăng.');
    if (postNow && !confirm(`Đăng ngay lên ${pageIds.length} fanpage?`)) return;

    submitBtn.disabled = true;
    try {
      if (D.edit) await api('PATCH', `/api/posts/${D.id}`, body);
      else await api('POST', '/api/posts', body);
      location.href = '/?tab=pending';
    } catch (err) {
      showError(err.message);
      submitBtn.disabled = false;
    }
  });

  render();
})();
