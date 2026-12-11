# SPDX-License-Identifier: MIT OR Apache-2.0
"""Browser checks for the canonical Mu Present zoom contract.

These are actual Chromium checks against the same ESM the Jupyter widget ships.
They are skipped when Playwright or its browser is not installed; the venv used
for Journals qualification has both.
"""
from __future__ import annotations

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
const state = {spec:line(),status:'ready',last_event:null};
const listeners = {};
window.model = {get:(k)=>state[k],set:(k,v)=>{state[k]=v;if(k==='spec'&&listeners['change:spec'])listeners['change:spec']();},save_changes:()=>{},on:(k,fn)=>{listeners[k]=fn;}};
window.mount = (kind)=>{state.spec=kind==='bars'?bars():kind==='scatter'?scatter():line();listeners['change:spec']?.();};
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
        (root / "index.html").write_text(HTML)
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


if __name__ == "__main__":
    unittest.main()
