# WaveLab WebGPU qualification

Generated: 2026-12-12T09:22:58Z

## Adapters and framebuffer

- **hardware**: mode `webgpu`, adapter `nvidia/ampere` class `hardware`, framebuffer `1918×995`, plot `1742×893`
  - 60 Hz: p50 2.9000000953674316 ms, p95 6.599999904632568 ms, within budget: True
  - 30 Hz: p50 2.6000003814697266 ms, p95 6.099999904632568 ms, within budget: True
  - readback: ok=True, max channel delta=2, mean=0.8367346938775511
  - kernel-free playback advanced: True
- **software**: mode `webgpu`, adapter `google/swiftshader` class `software`, framebuffer `1918×995`, plot `1742×893`
  - 60 Hz: p50 41.30000019073486 ms, p95 50.09999990463257 ms, within budget: False
  - 30 Hz: p50 37.59999990463257 ms, p95 43.5 ms, within budget: False
  - readback: ok=True, max channel delta=2, mean=0.7959183673469388
  - kernel-free playback advanced: True

## Wave/time variants

- hardware · wavelength-0.03: 1524062 / 2073600 pixels changed, bbox (65, 16, 1881, 1068)
- hardware · separation-0.12: 1538943 / 2073600 pixels changed, bbox (65, 16, 1881, 1068)
- hardware · time 0.00 → 0.75: 1539588 / 2073600 pixels changed, bbox (65, 88, 1868, 1068)
- hardware · time 0.75 → 1.50: 1538169 / 2073600 pixels changed, bbox (65, 88, 1881, 1068)
- software · wavelength-0.03: 1520240 / 2073600 pixels changed, bbox (65, 16, 1881, 1064)
- software · separation-0.12: 1535788 / 2073600 pixels changed, bbox (65, 16, 1881, 1064)
- software · time 0.00 → 0.75: 1539297 / 2073600 pixels changed, bbox (65, 88, 1881, 1068)
- software · time 0.75 → 1.50: 1537620 / 2073600 pixels changed, bbox (65, 88, 1881, 1068)

## VFS media

- wavelab-animation-1080p.mp4: 1210199 bytes, 1920×1080 h264 @ 60/1, CID match True, SHA match True
- wavelab-animation-1080p.webm: 482797 bytes, 1920×1080 vp9 @ 60/1, CID match True, SHA match True
- wavelab-animation-640.gif: 2190659 bytes, 640×360 gif @ 25/2, CID match True, SHA match True
