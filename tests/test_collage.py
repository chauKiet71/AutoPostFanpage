"""Test phan tinh toan cua trang Ghep anh (static/collage-core.js) bang Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parent.parent / "static" / "collage-core.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="can Node.js")


def run_js(body: str):
    script = f"const C = require({json.dumps(str(CORE))});\nconsole.log(JSON.stringify((() => {{{body}}})()));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_cover_rect_crops_center_without_distortion():
    # Anh ngang: cat hai ben, giu het chieu cao.
    assert run_js("return C.coverRect(1920, 960, 540, 960)") == {"x": 690, "y": 0, "w": 540, "h": 960}
    # Anh doc qua dai: cat tren duoi.
    assert run_js("return C.coverRect(540, 1920, 540, 960)") == {"x": 0, "y": 480, "w": 540, "h": 960}


def test_layout_is_diagonal_and_flips():
    assert run_js("return C.arrange(['P1','P2'], ['K1','K2'])") == ["K1", "P1", "P2", "K2"]
    assert run_js("return C.arrange(['P1','P2'], ['K1','K2'], true)") == ["P1", "K1", "K2", "P2"]


def test_bag_uses_every_image_before_repeating():
    drawn = run_js("const b = new C.Bag([1,2,3,4,5,6]); return Array.from({length: 12}, () => b.draw())")
    assert sorted(drawn[:6]) == sorted(drawn[6:]) == [1, 2, 3, 4, 5, 6]


def test_bag_never_repeats_inside_one_collage():
    pairs = run_js("""const b = new C.Bag([1,2,3]);
        return Array.from({length: 200}, () => { const x = b.draw(); return [x, b.draw([x])]; })""")
    assert all(a != b and None not in (a, b) for a, b in pairs)


def test_bag_avoids_old_images_only_when_possible():
    assert run_js("""const out = [];
        for (let i = 0; i < 50; i++) out.push(new C.Bag([1,2,3]).draw([], [1,2]));
        return out""") == [3] * 50
    assert run_js("return new C.Bag([1,2]).draw([1], [1,2])") == 2
    assert run_js("return new C.Bag([1]).draw([1])") is None


def test_bag_remove_drops_unreadable_image():
    assert run_js("const b = new C.Bag([1,2]); b.draw(); b.remove(1); return [b.draw(), b.draw(), b.size]") == [2, 2, 1]


def test_sort_files_skips_heic_hidden_and_other_files():
    assert run_js("""const r = C.sortFiles(['a.JPG','b.webp','c.HEIC','._a.jpg','note.txt'].map(name => ({name})));
        return [r.images.map(f => f.name), r.heic]""") == [["a.JPG", "b.webp"], 1]


# Moi ky tu rong 0.5 x co chu.
FIT = """const fit = (t, box = {}) => C.fitText(t, {width: 940, height: 1200, maxSize: 130, minSize: 28, ...box},
    (x, size) => x.length * size * 0.5);"""


def test_fit_text_empty_draws_nothing():
    assert run_js(FIT + "return [fit(''), fit('  \\n ')]") == [None, None]


def test_fit_text_short_uses_max_size_and_keeps_line_breaks():
    r = run_js(FIT + "return fit('Xin chào\\r\\nbạn')")
    assert r["size"] == 130 and r["lines"] == ["Xin chào", "bạn"]


def test_fit_text_wraps_and_shrinks_to_stay_inside_box():
    text = " ".join(["tiếng"] * 33)
    r = run_js(FIT + f"return fit({json.dumps(text)}, {{height: 400}})")
    assert " ".join(r["lines"]) == text
    assert r["size"] < 130 and len(r["lines"]) * r["lineHeight"] <= 400
    assert all(len(line) * r["size"] * 0.5 <= 940 for line in r["lines"])


def test_fit_text_breaks_word_too_long_for_box():
    r = run_js(FIT + "return fit('a'.repeat(200))")
    assert "".join(r["lines"]) == "a" * 200
    assert all(len(line) * r["size"] * 0.5 <= 940 for line in r["lines"])
