# SPDX-License-Identifier: MIT OR Apache-2.0
"""Browser checks for the canonical Mu Present zoom contract.

These are actual Chromium checks against the same ESM the Jupyter widget ships.
They are skipped when Playwright or its browser is not installed; the venv used
for Journals qualification has both.
"""
from __future__ import annotations

import base64
import functools
import http.server
import json
import pathlib
import sys
import tempfile
import threading
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

try:
    from mu_present import MuPresent
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover - optional integration deps
    MuPresent = None
    sync_playwright = None
    IMPORT_ERROR = exc


HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:20px;background:#fff}#root{max-width:720px}
</style></head><body><div id="root"></div><script type="module">
import Mu from './mu_present.mjs';
const line = () => ({schema:'soil.mu.plot.v1',kind:'line',title:'Line zoom check','x-label':'sample','y-label':'value',
  series:[{name:'signal',kind:'line',points:Array.from({length:96},(_,i)=>({x:i,y:i*10+Math.sin(i)*5,label:'p'+i}))}]});
const bars = () => ({schema:'soil.mu.plot.v1',kind:'bars',title:'Bar zoom check','x-label':'status','y-label':'count',
  series:[{name:'counts',kind:'bars',points:[{x:0,y:3,label:'open'},{x:1,y:5,label:'review'},{x:2,y:2,label:'closed'}]}]});
const scatter = () => ({schema:'soil.mu.plot.v1',kind:'scatter',title:'Scatter zoom check','x-label':'x','y-label':'y',
  series:[{name:'points',kind:'scatter',points:Array.from({length:80},(_,i)=>({x:i,y:(i*37)%100,label:'s'+i}))}]});
const irregular = () => ({schema:'soil.mu.plot.v1',kind:'line',title:'Irregular line check','x-label':'x','y-label':'value',
  series:[{name:'irregular',kind:'line',points:[{x:0,y:0,label:'a'},{x:1,y:10,label:'b'},{x:1.4,y:3,label:'c'},{x:3,y:12,label:'d'},{x:10,y:1,label:'e'}]}]});
const multi = () => ({schema:'soil.mu.plot.v1',kind:'line',title:'Multi-grid check','x-label':'x','y-label':'value',
  series:[{name:'coarse',kind:'line',points:[{x:0,y:1},{x:2,y:null},{x:4,y:3},{x:6,y:2}]},
          {name:'fine',kind:'line',points:[{x:1,y:2},{x:2,y:7},{x:3,y:4},{x:5,y:5},{x:7,y:1}]}]});
const missing = () => ({schema:'soil.mu.plot.v1',kind:'line',title:'Missing values check','x-label':'x','y-label':'value',
  series:[{name:'gappy',kind:'line',points:[{x:0,y:1,label:'a'},{x:1,y:null,label:'missing'},{x:2,y:3,label:'c'},{x:3,y:null,label:'missing'},{x:4,y:5,label:'e'}]}]});
const duplicate = () => ({schema:'soil.mu.plot.v1',kind:'line',title:'Duplicate x check','x-label':'x','y-label':'value',
  series:[{name:'dupes',kind:'line',points:[{x:0,y:1,label:'a'},{x:2,y:10,label:'first-at-2'},{x:2,y:20,label:'second-at-2'},{x:2,y:30,label:'third-at-2'},{x:5,y:5,label:'e'}]}]});
const field = () => ({schema:'soil.mu.plot.v1',kind:'heatmap',title:'Scalar field check','x-label':'x (m)','y-label':'y (m)','z-label':'amplitude',
  field:{schema:'soil.field.scalar.v1',provider:'soil:waves@1.0.0',nx:31,ny:31,x0:-1,x1:1,y0:-1,y1:1,unit:'amplitude','z-min':-1,'z-max':1,
    values:Array.from({length:31*31},(_,i)=>{const ix=i%31,iy=Math.floor(i/31);return Math.sin(ix/4)*Math.cos(iy/5);})}});
const specs = {line, bars, scatter, irregular, multi, missing, duplicate, field};
const state = {spec:line(),status:'ready',last_event:null};
const listeners = {};
const events = [];
window.events = events;
window.model = {get:(k)=>state[k],set:(k,v)=>{state[k]=v;if(k==='last_event'&&v)events.push(v);if(k==='spec'&&listeners['change:spec'])listeners['change:spec']();},save_changes:()=>{},on:(k,fn)=>{listeners[k]=fn;}};
window.mount = (kind)=>{state.spec=(specs[kind]||line)();listeners['change:spec']?.();};
window.mu = await Mu.render({model:window.model,el:document.getElementById('root')});
window.muEl = document.getElementById('root');
</script></body></html>"""


class MuZoomBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if MuPresent is None or sync_playwright is None:
            raise unittest.SkipTest(f"browser dependencies unavailable: {IMPORT_ERROR}")
        cls.tmp = tempfile.TemporaryDirectory(prefix="mu-zoom-browser-")
        root = pathlib.Path(cls.tmp.name)
        (root / "mu_present.mjs").write_text(MuPresent._esm)
        # The real widget injects anywidget CSS. The standalone harness must do
        # the same so SVG custom properties (grid, axes, crosshair) resolve and
        # a pixel test observes what Chromium actually paints in Jupyter.
        page = HTML.replace("</style>", MuPresent._css + "</style>", 1)
        (root / "index.html").write_text(page)
        cls.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            functools.partial(http.server.SimpleHTTPRequestHandler, directory=cls.tmp.name),
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/index.html"
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(headless=True)
        except Exception as exc:  # pragma: no cover - browser not installed
            cls.playwright.stop()
            cls.server.shutdown()
            raise unittest.SkipTest(f"Chromium is unavailable: {exc}")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "browser", None):
            cls.browser.close()
        if getattr(cls, "playwright", None):
            cls.playwright.stop()
        if getattr(cls, "server", None):
            cls.server.shutdown()
        if getattr(cls, "tmp", None):
            cls.tmp.cleanup()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 900, "height": 700})
        self.page.goto(self.url)
        self.page.wait_for_selector(".mu-card svg .mu-marks")

    def tearDown(self):
        self.page.close()

    def view(self):
        return self.page.evaluate("window.muEl._muView")

    def geometry(self):
        return self.page.evaluate("window.muEl._muGeometry")

    def hover_at_fraction(self, fraction, y_fraction=0.5):
        # CSS sizing scales the SVG below its 720x330 viewBox. Keep the pointer
        # a sub-pixel inside the plot so browser rounding at the exact axis edge
        # cannot turn a boundary probe into an outside-plot pointer.
        fraction = max(0.001, min(0.999, fraction))
        y_fraction = max(0.001, min(0.999, y_fraction))
        geom = self.geometry()
        box = self.page.locator("svg").bounding_box()
        x = box["x"] + (geom["L"] + fraction * (geom["W"] - geom["L"] - geom["R"])) * box["width"] / geom["W"]
        y = box["y"] + (geom["T"] + y_fraction * (geom["H"] - geom["T"] - geom["B"])) * box["height"] / geom["H"]
        self.page.mouse.move(x, y)
        self.page.wait_for_timeout(30)
        return self.page.evaluate("window.muEl._muHover")

    def hover_at_data_x(self, x, y_fraction=0.5):
        view = self.view()
        fraction = (x - view["x0"]) / (view["x1"] - view["x0"])
        return self.hover_at_fraction(fraction, y_fraction)

    def hover_at_data(self, x, y):
        view = self.view()
        x_fraction = (x - view["x0"]) / (view["x1"] - view["x0"])
        y_fraction = 1 - (y - view["y0"]) / (view["y1"] - view["y0"])
        return self.hover_at_fraction(x_fraction, y_fraction)

    def pixels(self, clip):
        shot = self.page.screenshot(clip=clip)
        return self.page.evaluate(
            """async ({b64}) => {
              const img = new Image();
              img.src = 'data:image/png;base64,' + b64;
              await img.decode();
              const canvas = document.createElement('canvas');
              canvas.width = img.width; canvas.height = img.height;
              const ctx = canvas.getContext('2d');
              ctx.drawImage(img, 0, 0);
              return Array.from(ctx.getImageData(0, 0, canvas.width, canvas.height).data);
            }""",
            {"b64": base64.b64encode(shot).decode("ascii")},
        )

    @staticmethod
    def pixel_delta(left, right, threshold=4):
        changed = 0
        for index in range(0, min(len(left), len(right)), 4):
            if max(abs(left[index + channel] - right[index + channel]) for channel in range(3)) > threshold:
                changed += 1
        return changed

    @staticmethod
    def nearest(xs, x):
        index = 0
        while index < len(xs) and xs[index] < x:
            index += 1
        if index <= 0:
            return xs[0]
        if index >= len(xs):
            return xs[-1]
        return xs[index - 1] if x - xs[index - 1] <= xs[index] - x else xs[index]

    def wheel(self, *, ctrl=True, delta=-120):
        return self.page.evaluate(
            """({ctrl,delta}) => {
              const svg = document.querySelector('svg');
              const r = svg.getBoundingClientRect();
              const ev = new WheelEvent('wheel', {deltaY: delta, clientX: r.left + r.width / 2,
                clientY: r.top + r.height / 2, ctrlKey: ctrl, bubbles: true, cancelable: true});
              svg.dispatchEvent(ev);
              return ev.defaultPrevented;
            }""",
            {"ctrl": ctrl, "delta": delta},
        )

    def test_line_zoom_changes_only_x_and_keeps_page_scroll(self):
        before = self.view()
        self.assertFalse(self.wheel(ctrl=False, delta=120), "ordinary wheel must preserve page scroll")
        unchanged = self.view()
        self.assertEqual(before, unchanged)
        self.assertTrue(self.wheel(ctrl=True, delta=-120), "ctrl+wheel is the intentional chart zoom")
        zoomed = self.view()
        self.assertAlmostEqual(before["y0"], zoomed["y0"], places=12)
        self.assertAlmostEqual(before["y1"], zoomed["y1"], places=12)
        self.assertLess(zoomed["x1"] - zoomed["x0"], before["x1"] - before["x0"])

    def test_line_zoom_clamps_min_span_and_pan_clamps_extent(self):
        before = self.view()
        for _ in range(40):
            self.wheel(ctrl=True, delta=-120)
        narrow = self.view()
        full_span = before["x1"] - before["x0"]
        self.assertGreaterEqual(narrow["x1"] - narrow["x0"], full_span * 0.01 - 1e-9)
        self.assertLessEqual(narrow["x1"] - narrow["x0"], full_span * 0.02)
        self.assertAlmostEqual(before["y0"], narrow["y0"], places=12)
        self.assertAlmostEqual(before["y1"], narrow["y1"], places=12)
        for _ in range(40):
            self.page.evaluate("""() => { const ev = new KeyboardEvent('keydown', {key:'ArrowRight', bubbles:true, cancelable:true}); document.querySelector('svg').dispatchEvent(ev); }""")
        panned = self.view()
        self.assertLessEqual(panned["x1"], before["x1"] + 1e-9)
        self.assertGreaterEqual(panned["x0"], before["x0"] - 1e-9)
        self.assertAlmostEqual(before["y0"], panned["y0"], places=12)
        self.assertAlmostEqual(before["y1"], panned["y1"], places=12)
        for _ in range(80):
            self.wheel(ctrl=True, delta=120)
        reset = self.view()
        self.assertAlmostEqual(reset["x0"], before["x0"], places=9)
        self.assertAlmostEqual(reset["x1"], before["x1"], places=9)
        self.assertAlmostEqual(reset["y0"], before["y0"], places=12)
        self.assertAlmostEqual(reset["y1"], before["y1"], places=12)

    def test_auto_scale_y_is_menu_only(self):
        before = self.view()
        for _ in range(24):
            self.wheel(ctrl=True, delta=-120)
        zoomed = self.view()
        self.page.click(".mu-menu-btn")
        self.page.click('[data-act="autoy"]')
        auto = self.view()
        self.assertAlmostEqual(zoomed["x0"], auto["x0"], places=12)
        self.assertAlmostEqual(zoomed["x1"], auto["x1"], places=12)
        self.assertNotAlmostEqual(before["y0"], auto["y0"], places=6)

    def test_line_hover_pixel_sweep_draws_crosshair_at_every_interior_x(self):
        """Sweep actual Chromium pixels, not only DOM state.

        The canonical renderer draws the snapped crosshair as a dashed transient
        line. For each sampled pointer position this test captures a narrow
        vertical strip at the expected snapped x, clears hover, captures the same
        strip, and requires real changed pixels. A DOM/gap regression that leaves
        ``_muHover`` populated but paints nothing fails here.
        """
        self.page.evaluate("window.mount('irregular')")
        geom = self.geometry()
        box = self.page.locator("svg").bounding_box()
        view = self.view()
        plot_width = geom["W"] - geom["L"] - geom["R"]
        plot_height = geom["H"] - geom["T"] - geom["B"]
        strip_width = 7.0
        for index in range(0, 101, 4):
            fraction = max(0.001, min(0.999, index / 100.0))
            hover = self.hover_at_fraction(fraction)
            self.assertIsNotNone(hover, f"blank hover at fraction {fraction}")
            anchor = hover["anchorX"]
            anchor_x = box["x"] + (
                geom["L"] + (anchor - view["x0"]) / (view["x1"] - view["x0"]) * plot_width
            ) * box["width"] / geom["W"]
            clip_x = max(box["x"], min(box["x"] + box["width"] - strip_width, anchor_x - strip_width / 2))
            clip = {
                "x": clip_x,
                "y": box["y"] + geom["T"] * box["height"] / geom["H"],
                "width": strip_width,
                "height": plot_height * box["height"] / geom["H"],
            }
            active = self.pixels(clip)
            self.page.mouse.move(box["x"] - 8, box["y"] + box["height"] / 2)
            self.page.wait_for_timeout(35)
            self.assertIsNone(self.page.evaluate("window.muEl._muHover"))
            baseline = self.pixels(clip)
            changed = self.pixel_delta(active, baseline)
            self.assertGreaterEqual(
                changed, 2,
                f"crosshair did not paint at fraction {fraction} (anchor {anchor}, changed pixels {changed})",
            )

    def test_line_hover_sweep_is_continuous_and_clamped(self):
        self.page.evaluate("window.mount('irregular')")
        xs = self.page.evaluate("window.muEl._muSeries[0].xs")
        view = self.view()
        anchors = []
        for index in range(101):
            fraction = index / 100.0
            hover = self.hover_at_fraction(fraction)
            self.assertIsNotNone(hover, f"blank hover at fraction {fraction}")
            self.assertTrue(self.page.locator(".mu-tip").is_visible(), "tooltip must stay visible inside domain")
            pointer_x = view["x0"] + fraction * (view["x1"] - view["x0"])
            self.assertEqual(hover["anchorX"], self.nearest(xs, pointer_x),
                             f"midpoint Voronoi mismatch at fraction {fraction}")
            anchors.append(hover["anchorX"])
        self.assertEqual(anchors[0], xs[0])
        self.assertEqual(anchors[-1], xs[-1])
        self.assertEqual(anchors, sorted(anchors), "line hover anchor must be monotonic")

    def test_line_hover_zoom_pan_and_resize_stay_continuous(self):
        self.page.evaluate("window.mount('line')")
        for _ in range(12):
            self.wheel(ctrl=True, delta=-120)
        view = self.view()
        xs = [x for x in self.page.evaluate("window.muEl._muSeries[0].xs")
              if view["x0"] <= x <= view["x1"]]
        anchors = []
        for index in range(1, 100):
            fraction = index / 100.0
            hover = self.hover_at_fraction(fraction)
            self.assertIsNotNone(hover)
            pointer_x = view["x0"] + fraction * (view["x1"] - view["x0"])
            self.assertEqual(hover["anchorX"], self.nearest(xs, pointer_x))
            anchors.append(hover["anchorX"])
        self.assertEqual(anchors, sorted(anchors))
        self.assertTrue(all(view["x0"] <= x <= view["x1"] for x in anchors))
        self.page.set_viewport_size({"width": 680, "height": 620})
        # Chromium may still be relaying out the responsive SVG when the next
        # pointer move arrives; wait for the resize to settle before probing.
        self.page.wait_for_timeout(200)
        hover = self.hover_at_fraction(0.5)
        self.assertIsNotNone(hover)
        self.assertTrue(self.page.locator(".mu-tip").is_visible())

    def test_multiple_series_share_anchor_and_report_missing(self):
        self.page.evaluate("window.mount('multi')")
        hover = self.hover_at_data_x(2.0)
        self.assertIsNotNone(hover)
        self.assertEqual({row["series"] for row in hover["rows"]}, {"coarse", "fine"})
        self.assertTrue(all(abs(row["x"] - hover["anchorX"]) <= 1.0 for row in hover["rows"]))
        coarse = next(row for row in hover["rows"] if row["series"] == "coarse")
        self.assertEqual(coarse["x"], 2)
        self.assertIsNone(coarse["y"])
        self.assertIn("coarse: missing", self.page.locator(".mu-tip").inner_text())

    def test_duplicate_x_uses_first_source_sample_stably(self):
        self.page.evaluate("window.mount('duplicate')")
        hover = self.hover_at_data_x(2.0)
        self.assertIsNotNone(hover)
        self.assertEqual(hover["anchorX"], 2)
        self.assertEqual(hover["primary"]["label"], "first-at-2")
        self.assertEqual(hover["primary"]["y"], 10)

    def test_missing_line_breaks_and_clears_outside_plot(self):
        self.page.evaluate("window.mount('missing')")
        hover = self.hover_at_data_x(1.0)
        self.assertIsNotNone(hover)
        self.assertIsNone(hover["primary"])
        self.assertIn("gappy: missing", self.page.locator(".mu-tip").inner_text())
        box = self.page.locator("svg").bounding_box()
        self.page.mouse.move(box["x"] - 5, box["y"] + box["height"] / 2)
        self.page.wait_for_timeout(30)
        self.assertIsNone(self.page.evaluate("window.muEl._muHover"))
        self.assertFalse(self.page.locator(".mu-tip").is_visible())

    def test_scatter_nearest_distance_hysteresis_and_clear(self):
        self.page.evaluate("window.mount('scatter')")
        first = self.hover_at_data(0, 0)
        self.assertIsNotNone(first)
        anchor = first["anchorX"]
        still = self.hover_at_data(0.18, 0)
        self.assertEqual(still["anchorX"], anchor, "small pointer motion must not flicker scatter selection")
        self.page.mouse.move(2, 2)
        self.page.wait_for_timeout(30)
        self.assertIsNone(self.page.evaluate("window.muEl._muHover"))

    def test_bars_hover_uses_stable_category_bands(self):
        self.page.evaluate("window.mount('bars')")
        anchors = [self.hover_at_fraction(i / 50.0)["anchorX"] for i in range(51)]
        self.assertEqual(anchors, sorted(anchors))
        self.assertEqual(set(anchors), {0, 1, 2})

    def test_table_and_csv_keep_typed_rows_after_hover(self):
        self.page.evaluate("window.mount('missing')")
        self.hover_at_data_x(1.0)
        self.page.click(".mu-menu-btn")
        self.page.click('[data-act="table"]')
        table = self.page.locator(".mu-table").inner_text()
        self.assertIn("missing", table)
        self.page.click(".mu-menu-btn")
        with self.page.expect_download() as download:
            self.page.click('[data-act="csv"]')
        path = download.value.path()
        self.assertIsNotNone(path)
        text = pathlib.Path(path).read_text()
        self.assertIn('"id","label","series","x","y"', text)
        self.assertIn("gappy:1", text)

    def test_keyboard_and_touch_hover_contract(self):
        self.page.evaluate("window.mount('irregular')")
        hover = self.hover_at_fraction(0.5)
        self.assertIsNotNone(hover)
        self.page.locator("svg").focus()
        self.page.keyboard.press("Enter")
        selected = self.page.evaluate("window.muEl._muHover")
        self.assertIsNotNone(selected)
        self.page.keyboard.press("Escape")
        self.assertIsNone(self.page.evaluate("window.muEl._muHover"))
        geom = self.geometry()
        box = self.page.locator("svg").bounding_box()
        self.page.evaluate("""({x,y}) => {
          const svg = document.querySelector('svg');
          const ev = new PointerEvent('pointermove', {clientX:x, clientY:y, pointerType:'touch', bubbles:true});
          svg.dispatchEvent(ev);
        }""", {"x": box["x"] + (geom["L"] + (geom["W"] - geom["L"] - geom["R"]) * 0.5) * box["width"] / geom["W"],
              "y": box["y"] + (geom["T"] + (geom["H"] - geom["T"] - geom["B"]) * 0.5) * box["height"] / geom["H"]})
        self.page.wait_for_timeout(30)
        self.assertIsNotNone(self.page.evaluate("window.muEl._muHover"))

    def test_bars_have_no_continuous_zoom(self):
        self.page.evaluate("window.mount('bars')")
        before = self.view()
        self.assertFalse(self.wheel(ctrl=True, delta=-120))
        self.assertEqual(before, self.view())

    def test_scatter_xy_is_explicit_opt_in(self):
        self.page.evaluate("window.mount('scatter')")
        before = self.view()
        self.assertTrue(self.wheel(ctrl=True, delta=-120))
        x_only = self.view()
        self.assertAlmostEqual(before["y0"], x_only["y0"], places=12)
        self.assertAlmostEqual(before["y1"], x_only["y1"], places=12)
        self.page.click(".mu-menu-btn")
        self.page.click('[data-act="xy"]')
        self.wheel(ctrl=True, delta=-120)
        xy = self.view()
        self.assertNotAlmostEqual(x_only["y0"], xy["y0"], places=6)
        self.assertNotAlmostEqual(x_only["y1"], xy["y1"], places=6)


    def test_heatmap_paints_typed_cells_and_hover_reads_value(self):
        self.page.evaluate("window.mount('field')")
        self.page.wait_for_selector(".mu-field rect")
        field = self.page.evaluate("window.muEl._muField")
        self.assertEqual(field["nx"], 31)
        self.assertEqual(field["ny"], 31)
        self.assertEqual(field["cells"], 961)
        marks = self.page.locator(".mu-field rect").count()
        self.assertEqual(marks, 961)
        # No continuous zoom is offered for a discrete field.
        before = self.view()
        self.assertFalse(self.wheel(ctrl=True, delta=-120))
        self.assertEqual(before, self.view())
        box = self.page.locator("svg").bounding_box()
        geom = self.geometry()
        self.page.mouse.move(box["x"] + box["width"] * 0.45,
                             box["y"] + box["height"] * 0.45)
        self.page.wait_for_timeout(40)
        hover = self.page.evaluate("window.muEl._muHover")
        self.assertEqual(hover["mode"], "heatmap")
        self.assertIsNotNone(hover["primary"]["z"])
        self.assertIn("amplitude", self.page.locator(".mu-tip").inner_text())
        # A real click on a painted cell emits a typed field selection.
        self.page.locator(".mu-field rect").nth(480).click()
        events = self.page.evaluate("window.events")
        clicks = [event for event in events if event.get("kind") == "click"]
        self.assertTrue(clicks)
        self.assertIsNotNone(clicks[-1]["z"])

if __name__ == "__main__":
    unittest.main()
