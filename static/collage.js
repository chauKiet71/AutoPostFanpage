// Trang Ghep anh: chon folder tren may, ghep 4 anh (2x2) hoac lay 1 anh, chen chu bang canvas trong trinh duyet.
// Chi upload len Cloudinary khi bam "Tao bai".
(() => {
  const { sortFiles, coverRect, Bag, arrange, fitText } = CollageCore;
  const $ = (id) => document.getElementById(id);
  const WIDTH = 1080;
  const HEIGHT = 1920;
  const MAX_COUNT = 50;
  // Khung chu o giua anh, chua le hai ben cho vien chu.
  const TEXT_BOX = { width: 940, height: 1700, maxSize: 60, minSize: 16 };
  const fontOf = (size) => `bold ${size}px Arial, sans-serif`;
  // perFolder: so anh rut tu moi folder cho 1 anh thanh pham; layout: thu tu file tu trai sang phai, tren xuong duoi.
  const TABS = [
    { id: 'four', kinds: ['people', 'knowledge'], perFolder: 2, columns: 2, canFlip: true,
      layout: (card) => arrange(card.picked.people, card.picked.knowledge, card.flipped) },
    { id: 'one', kinds: ['single'], perFolder: 1, columns: 1, canFlip: false,
      layout: (card) => card.picked.single },
  ];
  const KINDS = TABS.flatMap((tab) => tab.kinds);
  const tabOf = (kind) => TABS.find((tab) => tab.kinds.includes(kind));
  const LABELS = { people: 'Folder ảnh Người', knowledge: 'Folder ảnh Tri thức', single: 'Folder ảnh' };
  const perKind = (value) => Object.fromEntries(KINDS.map((kind) => [kind, value]));
  const bags = perKind(null);
  const heic = perKind(0);
  const unreadable = perKind(0);
  // Nho folder giua cac lan mo trang (File System Access API: Chrome/Edge tren may tinh).
  const canRemember = 'showDirectoryPicker' in window;
  const folders = perKind(null); // FileSystemDirectoryHandle
  const signatures = perKind('');
  let seq = 0;

  function showError(tab, msg) {
    const box = $(`${tab.id}-error`);
    box.textContent = msg;
    box.classList.toggle('hidden', !msg);
  }

  function showInfo(kind) {
    const skipped = heic[kind] + unreadable[kind];
    const folder = folders[kind] ? `${folders[kind].name} · ` : '';
    $(`${kind}-info`).textContent = `${folder}${bags[kind].size} ảnh`
      + (skipped ? ` · bỏ qua ${skipped} ảnh không đọc được${heic[kind] ? ' (HEIC: hãy đổi sang JPG)' : ''}` : '')
      + (folder ? ' · bấm để đổi folder' : '');
  }

  for (const kind of KINDS) {
    const input = $(`${kind}-input`);
    input.addEventListener('change', () => {
      if (!input.files.length) return;
      setImages(kind, input.files);
      showError(tabOf(kind), '');
    });
    if (!canRemember) continue;
    input.addEventListener('click', (e) => { // thay hop chon file cu bang hop chon folder nho duoc
      e.preventDefault();
      chooseFolder(kind);
    });
    restoreFolder(kind);
  }
  document.querySelectorAll('[data-folder-note]').forEach((note) => {
    note.textContent = canRemember
      ? 'Folder đã chọn được nhớ cho lần sau. Bấm vào ô folder khi muốn đổi.'
      : 'Trình duyệt này không nhớ được folder. Muốn khỏi chọn lại mỗi lần, hãy dùng Chrome hoặc Edge trên máy tính.';
  });

  function setImages(kind, files) {
    const found = sortFiles(files);
    bags[kind] = new Bag(found.images);
    heic[kind] = found.heic;
    unreadable[kind] = 0;
    showInfo(kind);
  }

  // IndexedDB la noi duy nhat luu duoc FileSystemDirectoryHandle.
  function savedFolders(mode, action) {
    return new Promise((resolve, reject) => {
      const open = indexedDB.open('collage', 1);
      open.onupgradeneeded = () => open.result.createObjectStore('folders');
      open.onerror = () => reject(open.error);
      open.onsuccess = () => {
        const tx = open.result.transaction('folders', mode);
        const req = action(tx.objectStore('folders'));
        tx.oncomplete = () => { open.result.close(); resolve(req.result); };
        tx.onabort = () => { open.result.close(); reject(tx.error); };
      };
    });
  }

  async function chooseFolder(kind) {
    const tab = tabOf(kind);
    let handle;
    try {
      handle = await window.showDirectoryPicker({ id: `collage-${kind}`, mode: 'read' });
    } catch (e) {
      if (e.name !== 'AbortError') showError(tab, `Không mở được folder: ${e.message}`);
      return; // bam Huy -> giu folder cu
    }
    showError(tab, '');
    try {
      await scanFolder(kind, handle);
    } catch (e) {
      showError(tab, e.message);
      return;
    }
    try {
      await savedFolders('readwrite', (store) => store.put(handle, kind));
    } catch (_) {
      showError(tab, 'Dùng được folder này nhưng trình duyệt không lưu lại được cho lần sau.');
    }
  }

  async function restoreFolder(kind) {
    try {
      const handle = await savedFolders('readonly', (store) => store.get(kind));
      if (!handle || folders[kind]) return;
      if (await handle.queryPermission({ mode: 'read' }) === 'granted') {
        await scanFolder(kind, handle);
      } else if (!folders[kind]) { // trinh duyet chi cho hoi quyen khi nguoi dung bam nut
        folders[kind] = handle;
        $(`${kind}-info`).textContent = `${handle.name} · đã nhớ, bấm “${$(`${tabOf(kind).id}-generate`).textContent}” để dùng lại`;
      }
    } catch (e) {
      if (!folders[kind]) showError(tabOf(kind), e.message);
    }
  }

  // Moi file trong folder, tinh ca folder con.
  async function listFiles(dir, path = '') {
    const files = [];
    for await (const entry of dir.values()) {
      if (entry.kind === 'directory') files.push(...await listFiles(entry, `${path}${entry.name}/`));
      else files.push({ path: path + entry.name, file: await entry.getFile() });
    }
    return files;
  }

  // Doc lai folder. Noi dung khong doi thi giu nguyen tui rut de anh khong lap lai som.
  async function scanFolder(kind, handle) {
    let files;
    try {
      files = await listFiles(handle);
    } catch (e) {
      throw new Error(`Không đọc được folder “${handle.name}” (có thể đã bị xóa hoặc đổi tên). Hãy chọn lại ở ô “${LABELS[kind]}”.`);
    }
    const signature = files.map(({ path, file }) => `${path}|${file.size}|${file.lastModified}`).sort().join('\n');
    if (bags[kind] && folders[kind] === handle && signatures[kind] === signature) return;
    folders[kind] = handle;
    signatures[kind] = signature;
    setImages(kind, files.map(({ file }) => file));
  }

  // Truoc khi ghep: xin lai quyen neu can va nhan anh moi them vao folder.
  async function refreshFolders(tab) {
    const saved = tab.kinds.filter((kind) => folders[kind]);
    for (const kind of saved) {
      const handle = folders[kind];
      if (await handle.queryPermission({ mode: 'read' }) !== 'granted'
          && await handle.requestPermission({ mode: 'read' }) !== 'granted') {
        throw new Error(`Cần cho phép đọc folder “${handle.name}”: bấm nút tạo ảnh lại rồi chọn Cho phép, hoặc chọn folder khác.`);
      }
    }
    for (const kind of saved) await scanFolder(kind, folders[kind]);
  }

  const notEnough = (kind, n) => new Error(`${LABELS[kind]} cần ít nhất ${n} ảnh đọc được.`);

  function checkFolders(tab) {
    for (const kind of tab.kinds) {
      if (!bags[kind]) throw new Error(`Chọn ${LABELS[kind].replace('F', 'f')} trước.`);
      if (bags[kind].size < tab.perFolder) throw notEnough(kind, tab.perFolder);
    }
  }

  // Rut n anh khac nhau; anh hong thi loai khoi tui va rut tiep.
  async function pick(kind, n, avoid) {
    const bag = bags[kind];
    const picked = [];
    while (picked.length < n) {
      const file = bag.draw(picked, avoid);
      if (!file) throw notEnough(kind, n);
      try {
        (await createImageBitmap(file)).close();
        picked.push(file);
      } catch (_) {
        bag.remove(file);
        if (bags[kind] === bag) { unreadable[kind] += 1; showInfo(kind); }
      }
    }
    return picked;
  }

  // Chu trang vien den, can giua anh.
  function drawText(ctx, text) {
    const fit = fitText(text, TEXT_BOX, (t, size) => { ctx.font = fontOf(size); return ctx.measureText(t).width; });
    if (!fit) return;
    ctx.font = fontOf(fit.size);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round';
    ctx.lineWidth = fit.size * 0.2; // net ve ca 2 phia nen vien thay duoc = 1/10 co chu
    ctx.strokeStyle = '#000';
    ctx.fillStyle = '#fff';
    const each = (draw) => fit.lines.forEach((line, i) => draw(line, ctx.canvas.width / 2,
      ctx.canvas.height / 2 + (i - (fit.lines.length - 1) / 2) * fit.lineHeight));
    each((...a) => ctx.strokeText(...a)); // ve het vien truoc de vien dong nay khong de len chu dong kia
    each((...a) => ctx.fillText(...a));
  }

  // Moi tab co chu, so luong, thong bao va ket qua rieng.
  function setupTab(tab) {
    const el = (name) => $(`${tab.id}-${name}`);
    const text = el('text');
    let cards = [];

    async function compose(card) {
      card.version += 1;
      const { version } = card;
      const value = text.value;
      const canvas = document.createElement('canvas');
      canvas.width = WIDTH;
      canvas.height = HEIGHT;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#fff'; // PNG trong suot -> nen trang
      ctx.fillRect(0, 0, WIDTH, HEIGHT);
      ctx.imageSmoothingQuality = 'high';
      const files = tab.layout(card);
      const w = WIDTH / tab.columns;
      const h = HEIGHT / (files.length / tab.columns);
      for (const [i, file] of files.entries()) {
        const bmp = await createImageBitmap(file); // lan luot tung anh de do ton RAM
        const r = coverRect(bmp.width, bmp.height, w, h);
        ctx.drawImage(bmp, r.x, r.y, r.w, r.h, (i % tab.columns) * w, Math.floor(i / tab.columns) * h, w, h);
        bmp.close();
      }
      drawText(ctx, value);
      const blob = await new Promise((resolve) => { canvas.toBlob(resolve, 'image/jpeg', 0.92); });
      if (!blob) throw new Error('Trình duyệt không xuất được ảnh, hãy thử lại.');
      if (version !== card.version) return; // da co lan ghep moi hon
      card.text = value;
      if (card.url) URL.revokeObjectURL(card.url);
      card.blob = blob;
      card.url = URL.createObjectURL(blob);
      card.el.querySelector('img').src = card.url;
      const link = card.el.querySelector('[data-download]');
      link.href = card.url;
      link.download = card.name;
    }

    // Chu co the doi trong luc dang ghep / ngay truoc khi bam "Tao bai".
    async function syncText(card) {
      while (card.text !== text.value) await compose(card);
    }

    async function shuffle(card) {
      checkFolders(tab);
      const picked = {};
      for (const kind of tab.kinds) picked[kind] = await pick(kind, tab.perFolder, card.picked[kind] || []);
      card.picked = picked;
      await compose(card);
    }

    async function createPost(card) {
      await syncText(card);
      const url = await uploadToCloudinary(new File([card.blob], card.name, { type: 'image/jpeg' }), 'image',
        (pct) => { card.el.querySelector('[data-post]').textContent = `Đang tải ${pct}%`; });
      sessionStorage.setItem('collageImages', JSON.stringify([url]));
      location.href = '/posts/new?collage=1';
    }

    // Chay 1 thao tac tren the: khoa nut trong luc cho, bao loi neu co.
    async function run(card, action) {
      showError(tab, '');
      const buttons = card.el.querySelectorAll('button');
      buttons.forEach((b) => { b.disabled = true; });
      try {
        await action(card);
      } catch (e) {
        showError(tab, e.message);
      } finally {
        buttons.forEach((b) => { b.disabled = false; });
        card.el.querySelector('[data-post]').textContent = 'Tạo bài';
      }
    }

    function newCard() {
      seq += 1;
      const box = document.createElement('div');
      box.className = 'bg-white rounded-2xl border border-slate-200 overflow-hidden';
      const btn = 'px-2 py-2 rounded-lg border border-slate-300 hover:bg-slate-100 disabled:opacity-50';
      box.innerHTML = `
        <img alt="Ảnh ghép ${seq}" class="w-full bg-slate-100" style="aspect-ratio:9/16">
        <div class="p-2 grid grid-cols-2 gap-2 text-xs text-center">
          <button type="button" data-shuffle class="${btn}${tab.canFlip ? '' : ' col-span-2'}">Đổi ảnh khác</button>
          ${tab.canFlip ? `<button type="button" data-flip class="${btn}">Đảo chéo</button>` : ''}
          <a data-download class="${btn}">Tải về</a>
          <button type="button" data-post class="px-2 py-2 rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50">Tạo bài</button>
        </div>`;
      const card = { el: box, picked: {}, flipped: false, version: 0, text: null, blob: null, url: null, name: `ghep-anh-${Date.now()}-${seq}.jpg` };
      box.querySelector('[data-shuffle]').addEventListener('click', () => run(card, shuffle));
      if (tab.canFlip) {
        box.querySelector('[data-flip]').addEventListener('click', () => run(card, async () => {
          card.flipped = !card.flipped;
          await compose(card);
        }));
      }
      box.querySelector('[data-post]').addEventListener('click', () => run(card, createPost));
      return card;
    }

    // Sua chu -> ve lai cac anh da ghep, giu nguyen anh goc.
    let textTimer;
    text.addEventListener('input', () => {
      clearTimeout(textTimer);
      textTimer = setTimeout(async () => {
        try {
          for (const card of [...cards]) await syncText(card);
        } catch (e) {
          showError(tab, e.message);
        }
      }, 300);
    });

    el('generate').addEventListener('click', async () => {
      showError(tab, '');
      const count = Number(el('count').value);
      const controls = [el('generate'), ...tab.kinds.map((kind) => $(`${kind}-input`))];
      try {
        controls.forEach((c) => { c.disabled = true; });
        await refreshFolders(tab);
        checkFolders(tab);
        if (!Number.isInteger(count) || count < 1 || count > MAX_COUNT) throw new Error(`Số ảnh cần tạo từ 1 đến ${MAX_COUNT}.`);
        cards.forEach((c) => URL.revokeObjectURL(c.url));
        cards = [];
        el('results').innerHTML = '';
        for (let i = 0; i < count; i += 1) {
          el('status').textContent = `Đang tạo ${i + 1}/${count}…`;
          const card = newCard();
          await shuffle(card);
          await syncText(card);
          cards.push(card);
          el('results').appendChild(card.el);
        }
      } catch (e) {
        showError(tab, e.message);
      } finally {
        controls.forEach((c) => { c.disabled = false; });
        el('status').textContent = cards.length ? `Đã tạo ${cards.length} ảnh.` : '';
      }
    });
  }
  TABS.forEach(setupTab);

  // Tab dang mo nam trong dia chi (#one) nen tai lai trang van giu.
  function openTab(id) {
    const active = TABS.find((t) => t.id === id) || TABS[0];
    for (const t of TABS) {
      $(`${t.id}-panel`).hidden = t !== active;
      document.querySelector(`[data-tab="${t.id}"]`).setAttribute('aria-pressed', t === active);
    }
  }
  document.querySelectorAll('[data-tab]').forEach((b) => b.addEventListener('click', () => {
    history.replaceState(null, '', `#${b.dataset.tab}`);
    openTab(b.dataset.tab);
  }));
  window.addEventListener('hashchange', () => openTab(location.hash.slice(1)));
  openTab(location.hash.slice(1));
})();
