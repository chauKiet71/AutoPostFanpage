// Phan tinh toan cua trang Ghep anh (khong dung DOM, test bang Node: tests/test_collage.py).
const CollageCore = (() => {
  const IMAGE_EXT = /\.(jpe?g|png|webp|gif|bmp|avif|jfif)$/i;
  const HEIC_EXT = /\.(heic|heif)$/i;

  // Tach file trong folder: anh dung duoc / so anh HEIC (trinh duyet khong doc duoc).
  function sortFiles(files) {
    const visible = [...files].filter((f) => !f.name.startsWith('.'));
    return {
      images: visible.filter((f) => IMAGE_EXT.test(f.name)),
      heic: visible.filter((f) => HEIC_EXT.test(f.name)).length,
    };
  }

  // Vung cat giua anh goc (sw x sh) de lap day o (dw x dh) ma khong meo.
  function coverRect(sw, sh, dw, dh) {
    const scale = Math.max(dw / sw, dh / sh);
    const w = dw / scale;
    const h = dh / scale;
    return { x: (sw - w) / 2, y: (sh - h) / 2, w, h };
  }

  // Tui rut ngau nhien: dung het anh roi moi lap lai.
  class Bag {
    constructor(items, random = Math.random) {
      this.items = [...items];
      this.random = random;
      this.queue = [];
    }

    get size() { return this.items.length; }

    shuffled() {
      const a = [...this.items];
      for (let i = a.length - 1; i > 0; i -= 1) {
        const j = Math.floor(this.random() * (i + 1));
        [a[i], a[j]] = [a[j], a[i]];
      }
      return a;
    }

    // `used`: khong duoc trung (anh da co trong cung khung).
    // `avoid`: tranh neu con anh khac (anh cu khi bam "Doi anh khac").
    draw(used = [], avoid = []) {
      const banned = this.items.some((x) => !used.includes(x) && !avoid.includes(x))
        ? [...used, ...avoid] : used;
      const ok = (x) => !banned.includes(x);
      if (!this.items.some(ok)) return null;
      if (!this.queue.some(ok)) this.queue.push(...this.shuffled());
      return this.queue.splice(this.queue.findIndex(ok), 1)[0];
    }

    remove(item) {
      this.items = this.items.filter((x) => x !== item);
      this.queue = this.queue.filter((x) => x !== item);
    }
  }

  // Thu tu o: tren-trai, tren-phai, duoi-trai, duoi-phai. Mac dinh nguoi o tren-phai + duoi-trai.
  function arrange(people, knowledge, flipped = false) {
    const [a, b] = flipped ? [people, knowledge] : [knowledge, people];
    return [a[0], b[0], b[1], a[1]];
  }

  // Xuong dong theo tu. Tu dai hon khung thi cat theo ky tu (breakWords) hoac bao khong vua (null).
  function wrap(text, width, maxWidth, breakWords) {
    const lines = [];
    for (const row of text.split('\n')) {
      let line = '';
      for (const word of row.split(/\s+/).filter(Boolean)) {
        const joined = line ? `${line} ${word}` : word;
        if (width(joined) <= maxWidth) { line = joined; continue; }
        if (line) lines.push(line);
        line = word;
        if (width(word) <= maxWidth) continue;
        if (!breakWords) return null;
        line = '';
        for (const ch of word) {
          if (line && width(line + ch) > maxWidth) { lines.push(line); line = ''; }
          line += ch;
        }
      }
      lines.push(line);
    }
    return lines;
  }

  // Co chu lon nhat ma ca doan van vua khung. `measure(text, size)` tra ve be ngang.
  function fitText(raw, box, measure) {
    const text = raw.normalize('NFC').replace(/\r\n?/g, '\n').trim();
    if (!text) return null;
    for (let size = box.maxSize; ; size -= 4) {
      const last = size - 4 < box.minSize;
      const lines = wrap(text, (t) => measure(t, size), box.width, last);
      const lineHeight = size * 1.25;
      if (lines && (last || lines.length * lineHeight <= box.height)) return { size, lineHeight, lines };
    }
  }

  return { sortFiles, coverRect, Bag, arrange, fitText };
})();

if (typeof module !== 'undefined') module.exports = CollageCore;
