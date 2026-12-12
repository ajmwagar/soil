#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 OR MIT
"""Measure a live WaveLab browser control drag without touching the notebook.

The script opens an authenticated JupyterLab URL, optionally runs all cells,
instruments actual slider input -> next painted frame, frame intervals, long
tasks, DOM replacements and remote scene updates, then performs one mouse drag.
It records a short video and screenshots for before/after evidence.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import time

INSTRUMENT = r'''() => {
  const perf = window.__wlPerf = {inputs:[],paints:[],frames:[],longtasks:[],status:[],lastStatus:null,monitor:true,started:performance.now(),rebuilds:0,root:document.querySelector('.mu-wavelab'),dragStart:null,dragEnd:null};
  const markInputs = () => {
    const root=document.querySelector('.mu-wavelab'); if(root && root!==perf.root){perf.rebuilds++;perf.root=root;}
    for (const input of document.querySelectorAll('.mu-wavelab .wl-control input[type=range]')) {
      if (input.dataset.perfBound) continue; input.dataset.perfBound='1';
      input.addEventListener('input', (event) => {
        const t=performance.now(); if(perf.dragStart==null) perf.dragStart=t; const value=event.target.value; const param=event.target.closest('.wl-control')?.dataset.param || '';
        perf.inputs.push({t,value,param,phase:'input'});
        requestAnimationFrame(()=>requestAnimationFrame(()=>perf.paints.push({t:performance.now(),latency:performance.now()-t,value,param,phase:'input'})));
      }, {passive:true});
      input.addEventListener('change', (event) => { perf.dragEnd=performance.now(); perf.inputs.push({t:perf.dragEnd,value:event.target.value,param:event.target.closest('.wl-control')?.dataset.param||'',phase:'change'}); }, {passive:true});
    }
  };
  new MutationObserver(markInputs).observe(document.body,{childList:true,subtree:true}); markInputs();
  try { new PerformanceObserver((list)=>{ for (const e of list.getEntries()) perf.longtasks.push({start:e.startTime,duration:e.duration,name:e.name}); }).observe({type:'longtask',buffered:true}); } catch(_) {}
  const statusObs=new MutationObserver(()=>{ const st=document.querySelector('.mu-wavelab .wl-status'); if(st && st.textContent!==perf.lastStatus){ perf.lastStatus=st.textContent; perf.status.push({t:performance.now(),text:st.textContent}); } });
  statusObs.observe(document.body,{subtree:true,childList:true,characterData:true});
  let last=performance.now(); const loop=(t)=>{ perf.frames.push(t-last); last=t; if(perf.monitor) requestAnimationFrame(loop); }; requestAnimationFrame(loop);
}'''
SUMMARY = r'''() => {
 const p=window.__wlPerf||{}; const q=(a,x)=>{ if(!a.length) return null; const s=[...a].sort((m,n)=>m-n); return s[Math.min(s.length-1,Math.floor(s.length*x))]; };
 const inputs=p.inputs||[], paints=(p.paints||[]).map(x=>x.latency), frames=(p.frames||[]).filter(x=>x>0&&x<1000), lt=p.longtasks||[];
 const during=lt.filter(x=>p.dragStart!=null&&x.start>=p.dragStart&&x.start<=(p.dragEnd||performance.now())).map(x=>x.duration); const after=lt.filter(x=>p.dragEnd!=null&&x.start>p.dragEnd).map(x=>x.duration);
 const root=document.querySelector('.mu-wavelab'); const api=root?._wlApi; const st=p.status||[];
 return {inputs:inputs.length,input_phase:inputs.filter(x=>x.phase==='input').length,change_phase:inputs.filter(x=>x.phase==='change').length,dom_rebuilds:p.rebuilds,
  drag_ms:p.dragStart!=null&&p.dragEnd!=null?p.dragEnd-p.dragStart:null,
  input_to_paint_ms:{n:paints.length,p50:q(paints,.5),p95:q(paints,.95),p99:q(paints,.99),max:paints.length?Math.max(...paints):null},
  frame_intervals_ms:{n:frames.length,p50:q(frames,.5),p95:q(frames,.95),p99:q(frames,.99),max:frames.length?Math.max(...frames):null},
  long_tasks_all_ms:{n:lt.length,total:lt.reduce((a,b)=>a+b.duration,0),max:lt.length?Math.max(...lt.map(x=>x.duration)):null},
  long_tasks_during_drag_ms:{n:during.length,total:during.reduce((a,b)=>a+b,0),p95:q(during,.95),max:during.length?Math.max(...during):null},
  long_tasks_after_release_ms:{n:after.length,total:after.reduce((a,b)=>a+b,0),max:after.length?Math.max(...after):null},
  status_changes:st.length,status_tail:st.slice(-8),renderer_evidence:api?api.evidence():null,duration_ms:(performance.now()-(p.started||performance.now()))};
}'''


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", required=True, type=pathlib.Path)
    parser.add_argument("--run-all", action="store_true")
    parser.add_argument("--param", default="wavelength")
    parser.add_argument("--steps", type=int, default=70)
    parser.add_argument("--hold", type=float, default=0.025)
    parser.add_argument("--wait-after", type=float, default=5.0)
    parser.add_argument("--engine", choices=["chromium", "webkit"], default="chromium")
    parser.add_argument("--video", action="store_true")
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright

    out = args.output; out.mkdir(parents=True, exist_ok=True)
    args_list = ["--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan", "--disable-vulkan-surface"]
    with sync_playwright() as pw:
        if args.engine == "webkit":
            browser = pw.webkit.launch(headless=True)
        else:
            browser = pw.chromium.launch(headless=True, args=args_list)
        context_args = {"viewport": {"width": 1440, "height": 1100}}
        if args.video:
            context_args["record_video_dir"] = str(out / "video")
            context_args["record_video_size"] = {"width": 1280, "height": 720}
        context = browser.new_context(**context_args)
        page = context.new_page()
        page.goto(args.url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(9000)
        if args.run_all:
            page.get_by_role("menuitem", name="Run", exact=True).click()
            page.wait_for_timeout(300)
            page.get_by_role("menuitem", name="Run All Cells", exact=True).click()
            page.wait_for_timeout(16000)
        page.evaluate("() => { const nb=[...document.querySelectorAll('.jp-Notebook')].find(e=>e.offsetParent!==null); const w=nb?.querySelector('.mu-wavelab'); if(w) w.scrollIntoView({block:'center'}); }")
        page.wait_for_timeout(1000)
        page.screenshot(path=str(out / "before-drag.png"))
        page.evaluate(INSTRUMENT)
        slider = page.locator(f".mu-wavelab .wl-control[data-param={args.param}] input[type=range]").first
        box = slider.bounding_box()
        if not box:
            raise SystemExit("no WaveLab slider found")
        x0, x1 = box["x"] + 5, box["x"] + box["width"] - 5
        y = box["y"] + box["height"] / 2
        page.mouse.move(x0, y); page.mouse.down()
        for index in range(1, args.steps + 1):
            page.mouse.move(x0 + (x1 - x0) * index / args.steps, y)
            time.sleep(args.hold)
        page.mouse.up()
        page.wait_for_timeout(args.wait_after * 1000)
        data = page.evaluate(SUMMARY)
        page.screenshot(path=str(out / "after-drag.png"))
        video = None
        if args.video:
            video = page.video.path() if page.video else None
        (out / "metrics.json").write_text(json.dumps(data, indent=2) + "\n")
        if video:
            pathlib.Path(video).replace(out / "interaction.webm")
        print(json.dumps({"ok": True, "output": str(out), "mode": (data.get("renderer_evidence") or {}).get("mode"), "video": str(out / "interaction.webm") if args.video else None, **{k: data[k] for k in ("inputs", "input_phase", "change_phase", "dom_rebuilds", "input_to_paint_ms", "frame_intervals_ms", "long_tasks_during_drag_ms")}}, indent=2))
        context.close(); browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
