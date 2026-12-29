//! The tile surface: a Spore presented into a DockCanvas tile.
//!
//! Canvas (DockCanvas on Studio) owns the screen; this process owns
//! the guest. The host spawns `soil spore run <spore> --surface tile`
//! with `CANVAS_TILE_SCREEN` / `CANVAS_TILE_PORT` in the environment,
//! reserves the tile rect in its Mu page, and composites the frames
//! this presenter hands it. There is no HTML/webview fallback: if
//! the frame path is unavailable the surface fails loudly and the
//! host shows its honest error state at the rect.
//!
//! Frame path (macOS): guest RGBA -> BGRA into a double-buffered
//! IOSurface -> one JSON line to the host hub on 127.0.0.1:8919:
//!   {"kind":"soil","action":"frame","screen":"studio-2",
//!    "iosurface_id":N,"number":n,"w":1200,"h":1920,"format":"bgra"}
//! The host looks the surface up by id, uploads the single BGRA
//! plane to wgpu, and presents it in the tile overlay. Double
//! buffering means the host may still be reading frame n while the
//! guest writes frame n+1 into the other surface.
//!
//! Input path: the host writes JSON lines to this process's stdin
//! (named keys, absolute pointer positions in surface pixels,
//! scroll); `spawn_input_thread` turns them into the guest's
//! `InputQueue`. Esc is host-consumed (cancel) and never arrives.
//!
//! Off macOS there is no IOSurface, so presenting is a typed error
//! ([`TileError::UnsupportedPlatform`]) — except the explicit
//! proof sink: with `CANVAS_TILE_SINK=fake` the presenter converts
//! into owned double buffers and emits the same frame lines with
//! synthetic ids and `"fake":true`. That exists so the protocol +
//! conversion can be proven headless on a Linux build host against
//! a fake 8919 sink; it is opt-in by environment, logs a warning,
//! and is never the default on any platform.

use std::collections::VecDeque;
use std::fmt;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{Context, Result};
use soil_webgpu::{CanvasFrame, CanvasGpuPresenter, InputEvent, InputKey, InputQueue, PointerButton};

/// Why a tile frame could not be presented.
#[derive(Debug)]
pub enum TileError {
    /// IOSurface exists only on macOS; this build cannot seat a tile.
    UnsupportedPlatform,
    /// The DockCanvas hub on 127.0.0.1:<port> did not answer.
    HubUnreachable { port: u16, source: std::io::Error },
    /// IOSurface creation/locking failed (macOS only).
    #[cfg(target_os = "macos")]
    IoSurface(&'static str),
}

impl fmt::Display for TileError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            TileError::UnsupportedPlatform => write!(
                f,
                "the tile surface needs macOS IOSurface; this build cannot present \
                 into DockCanvas (use --surface frame or window here)"
            ),
            TileError::HubUnreachable { port, source } => write!(
                f,
                "DockCanvas tile hub at 127.0.0.1:{port} unreachable: {source}"
            ),
            #[cfg(target_os = "macos")]
            TileError::IoSurface(what) => write!(f, "IOSurface {what} failed"),
        }
    }
}

impl std::error::Error for TileError {}

/// Where frames go and which screen they belong to. The host sets
/// both in the child environment; defaults match the Studio seat
/// (studio-2 portrait, hub on 8919) so a manual run is unsurprising.
#[derive(Debug, Clone)]
pub struct TileConfig {
    pub screen: String,
    pub port: u16,
    /// Explicit headless proof sink (see module docs). Never default.
    pub fake_sink: bool,
}

impl TileConfig {
    pub fn from_env() -> Self {
        Self {
            screen: std::env::var("CANVAS_TILE_SCREEN")
                .ok()
                .filter(|s| !s.trim().is_empty())
                .unwrap_or_else(|| "studio-2".into()),
            port: std::env::var("CANVAS_TILE_PORT")
                .ok()
                .and_then(|v| v.parse().ok())
                .unwrap_or(8919),
            fake_sink: std::env::var("CANVAS_TILE_SINK").as_deref() == Ok("fake"),
        }
    }
}

/// One frame line for the host hub. `fake` marks proof-sink frames
/// so a synthetic id can never be mistaken for a real IOSurface.
pub fn frame_message_json(
    screen: &str,
    iosurface_id: u32,
    number: u64,
    width: u32,
    height: u32,
    fake: bool,
) -> String {
    format!(
        "{{\"kind\":\"soil\",\"action\":\"frame\",\"screen\":\"{}\",\"iosurface_id\":{},\"number\":{},\"w\":{},\"h\":{},\"format\":\"bgra\"{}}}",
        screen.replace('"', ""),
        iosurface_id,
        number,
        width,
        height,
        if fake { ",\"fake\":true" } else { "" }
    )
}

/// RGBA (guest order) -> BGRA (IOSurface order), row by row into a
/// possibly padded destination. Pure; the channel swap is the whole
/// point, so it is tested directly.
pub fn rgba_to_bgra(rgba: &[u8], width: u32, height: u32, dst: &mut [u8], dst_stride: usize) {
    let packed = width as usize * 4;
    for row in 0..height as usize {
        let src = &rgba[row * packed..(row + 1) * packed];
        let dst_row = &mut dst[row * dst_stride..row * dst_stride + packed];
        for (s, d) in src.as_chunks::<4>().0.iter().zip(dst_row.as_chunks_mut::<4>().0) {
            d[0] = s[2];
            d[1] = s[1];
            d[2] = s[0];
            d[3] = s[3];
        }
    }
}

/// One stdin input line from the host -> one guest input event.
/// Unknown shapes are dropped (None), never guessed at.
pub fn parse_input_line(line: &str) -> Option<InputEvent> {
    let value: serde_json::Value = serde_json::from_str(line.trim()).ok()?;
    let get_f32 = |key: &str| value.get(key).and_then(|v| v.as_f64()).map(|v| v as f32);
    let get_bool = |key: &str| value.get(key).and_then(|v| v.as_bool()).unwrap_or(false);
    match value.get("type")?.as_str()? {
        "key" => Some(InputEvent::Key(InputKey {
            key: value.get("key")?.as_str()?.to_string(),
            text: value
                .get("text")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
            pressed: get_bool("pressed"),
            shift: get_bool("shift"),
            control: get_bool("control"),
            alt: get_bool("alt"),
            meta: get_bool("meta"),
        })),
        "mouse" => {
            let (x, y) = (get_f32("x")?, get_f32("y")?);
            match value.get("action")?.as_str()? {
                "move" => Some(InputEvent::Moved { x, y }),
                action @ ("down" | "up") => Some(InputEvent::Button {
                    x,
                    y,
                    button: match value.get("button").and_then(|v| v.as_u64()) {
                        Some(3) => PointerButton::Right,
                        Some(2) => PointerButton::Middle,
                        _ => PointerButton::Left,
                    },
                    pressed: action == "down",
                }),
                _ => None,
            }
        }
        "scroll" => Some(InputEvent::Scrolled {
            x: get_f32("x")?,
            y: get_f32("y")?,
            lines: get_f32("lines")?,
        }),
        _ => None,
    }
}

/// Host stdin -> guest input queue, on its own thread. EOF means the
/// host cancelled the tile; the guest keeps its last frame until the
/// host kills this process (cancel is the host's act, not ours).
pub fn spawn_input_thread(queue: InputQueue) {
    std::thread::Builder::new()
        .name("soil-tile-input".into())
        .spawn(move || {
            let stdin = std::io::stdin();
            for line in stdin.lock().lines() {
                let Ok(line) = line else { break };
                if let Some(event) = parse_input_line(&line) {
                    queue
                        .lock()
                        .expect("input queue poisoned")
                        .push_back(event);
                }
            }
            eprintln!("soil: tile input closed (host cancelled or exited)");
        })
        .ok();
}

/// The double-buffered frame store behind the presenter.
enum Backend {
    /// Owned buffers + synthetic ids. Proof only, env opt-in.
    Fake { buffers: [Vec<u8>; 2], stride: usize },
    #[cfg(target_os = "macos")]
    IoSurface { surfaces: [macos::Surface; 2] },
    #[cfg(not(target_os = "macos"))]
    Unsupported,
}

/// Canvas presenter for the tile surface. Interactive by
/// construction: the guest polls input and presents until cancelled.
pub struct TilePresenter {
    size: (u32, u32),
    config: TileConfig,
    backend: Backend,
    /// Which buffer the next frame writes (the other may still be
    /// read by the host).
    back: usize,
    number: u64,
    hub: Option<TcpStream>,
}

impl TilePresenter {
    pub fn new(size: (u32, u32), config: TileConfig) -> Result<Self> {
        let (width, height) = size;
        let backend = if config.fake_sink {
            eprintln!(
                "soil: WARNING CANVAS_TILE_SINK=fake — frames go to a proof sink \
                 with synthetic IOSurface ids, not to DockCanvas"
            );
            let stride = (width as usize * 4 + 63) & !63;
            Backend::Fake {
                buffers: [vec![0u8; stride * height as usize], vec![0u8; stride * height as usize]],
                stride,
            }
        } else {
            #[cfg(target_os = "macos")]
            {
                Backend::IoSurface {
                    surfaces: [macos::Surface::create(width, height)?, macos::Surface::create(width, height)?],
                }
            }
            #[cfg(not(target_os = "macos"))]
            {
                Backend::Unsupported
            }
        };
        Ok(Self {
            size,
            config,
            backend,
            back: 0,
            number: 0,
            hub: None,
        })
    }

    fn connect_hub(&mut self) -> Result<()> {
        if self.hub.is_some() {
            return Ok(());
        }
        // The host spawns us after its hub is listening, but a manual
        // run may race it; retry briefly, then fail honestly.
        let mut last = None;
        for _ in 0..20 {
            match TcpStream::connect(("127.0.0.1", self.config.port)) {
                Ok(stream) => {
                    let _ = stream.set_nodelay(true);
                    // Drain hub replies so its socket buffer never
                    // fills and stalls frame lines.
                    if let Ok(read_half) = stream.try_clone() {
                        std::thread::Builder::new()
                            .name("soil-tile-hub-replies".into())
                            .spawn(move || {
                                for _line in BufReader::new(read_half).lines() {}
                            })
                            .ok();
                    }
                    self.hub = Some(stream);
                    return Ok(());
                }
                Err(e) => {
                    last = Some(e);
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
        }
        Err(TileError::HubUnreachable {
            port: self.config.port,
            source: last.expect("at least one connect attempt"),
        }
        .into())
    }

    fn emit(&mut self, iosurface_id: u32, fake: bool) -> Result<()> {
        self.connect_hub()?;
        let line = frame_message_json(
            &self.config.screen,
            iosurface_id,
            self.number,
            self.size.0,
            self.size.1,
            fake,
        );
        let hub = self.hub.as_mut().expect("connected above");
        writeln!(hub, "{line}")
            .and_then(|_| hub.flush())
            .with_context(|| format!("send frame {} to tile hub", self.number))?;
        Ok(())
    }
}

impl CanvasGpuPresenter for TilePresenter {
    fn size(&self) -> (u32, u32) {
        self.size
    }

    fn present(&mut self, frame: CanvasFrame) -> Result<()> {
        anyhow::ensure!(
            (frame.width, frame.height) == self.size,
            "tile frame is {}x{}, the granted surface is {}x{}",
            frame.width,
            frame.height,
            self.size.0,
            self.size.1
        );
        anyhow::ensure!(
            frame.rgba.len() == (frame.width * frame.height * 4) as usize,
            "tile frame rgba length {} does not match {}x{}",
            frame.rgba.len(),
            frame.width,
            frame.height
        );
        self.number += 1;
        let back = self.back;
        let (iosurface_id, fake) = match &mut self.backend {
            Backend::Fake { buffers, stride } => {
                let stride = *stride;
                rgba_to_bgra(&frame.rgba, frame.width, frame.height, &mut buffers[back], stride);
                (back as u32 + 1, true)
            }
            #[cfg(target_os = "macos")]
            Backend::IoSurface { surfaces } => {
                let surface = &mut surfaces[back];
                surface.write_bgra(&frame.rgba, frame.width, frame.height)?;
                (surface.id(), false)
            }
            #[cfg(not(target_os = "macos"))]
            Backend::Unsupported => return Err(TileError::UnsupportedPlatform.into()),
        };
        self.emit(iosurface_id, fake)?;
        self.back = 1 - back;
        Ok(())
    }
}

/// A fresh input queue for the tile surface (host stdin fills it).
pub fn input_queue() -> InputQueue {
    Arc::new(Mutex::new(VecDeque::new()))
}

#[cfg(target_os = "macos")]
mod macos {
    //! Minimal IOSurface FFI: create a single-plane BGRA surface,
    //! write BGRA rows under lock, hand out its id. No framework
    //! crate: the surface is the whole contract with DockCanvas.

    use std::ffi::c_void;

    use anyhow::Result;

    use super::{rgba_to_bgra, TileError};

    #[link(name = "IOSurface", kind = "framework")]
    #[link(name = "CoreFoundation", kind = "framework")]
    unsafe extern "C" {
        fn IOSurfaceCreate(properties: *const c_void) -> *mut c_void;
        fn IOSurfaceGetID(surface: *mut c_void) -> u32;
        fn IOSurfaceLock(surface: *mut c_void, options: u32, seed: *mut u32) -> i32;
        fn IOSurfaceUnlock(surface: *mut c_void, options: u32, seed: *mut u32) -> i32;
        fn IOSurfaceGetBaseAddress(surface: *mut c_void) -> *mut c_void;
        fn IOSurfaceGetBytesPerRow(surface: *mut c_void) -> usize;
        fn CFDictionaryCreateMutable(
            allocator: *const c_void,
            capacity: isize,
            key_callbacks: *const c_void,
            value_callbacks: *const c_void,
        ) -> *mut c_void;
        fn CFDictionarySetValue(dict: *mut c_void, key: *const c_void, value: *const c_void);
        fn CFNumberCreate(
            allocator: *const c_void,
            number_type: isize,
            value: *const c_void,
        ) -> *mut c_void;
        fn CFRelease(cf: *const c_void);
        static kIOSurfaceWidth: *const c_void;
        static kIOSurfaceHeight: *const c_void;
        static kIOSurfaceBytesPerElement: *const c_void;
        static kIOSurfaceBytesPerRow: *const c_void;
        static kIOSurfacePixelFormat: *const c_void;
        static kIOSurfaceAllocSize: *const c_void;
        static kCFTypeDictionaryKeyCallBacks: u8;
        static kCFTypeDictionaryValueCallBacks: u8;
    }

    const K_CF_NUMBER_SINT64: isize = 4;
    /// 'BGRA' fourcc.
    const PIXEL_FORMAT_BGRA: i64 = 0x4247_5241;

    /// One BGRA IOSurface. CF objects are reference-counted and
    /// thread-safe; the presenter drives it from one thread.
    pub struct Surface {
        raw: *mut c_void,
        id: u32,
    }

    // SAFETY: IOSurface is a CF type with atomic refcounting; all
    // access here is under IOSurfaceLock from the presenter thread.
    unsafe impl Send for Surface {}

    impl Surface {
        pub fn create(width: u32, height: u32) -> Result<Self> {
            let bytes_per_row = ((width as usize * 4) + 63) & !63;
            // SAFETY: dictionary/number construction follows the CF
            // create rule; every created object is released below,
            // the surface retains what it needs.
            unsafe {
                let dict = CFDictionaryCreateMutable(
                    std::ptr::null(),
                    0,
                    &raw const kCFTypeDictionaryKeyCallBacks as *const c_void,
                    &raw const kCFTypeDictionaryValueCallBacks as *const c_void,
                );
                if dict.is_null() {
                    return Err(TileError::IoSurface("CFDictionaryCreateMutable").into());
                }
                let mut set = |key: *const c_void, value: i64| {
                    let number = CFNumberCreate(
                        std::ptr::null(),
                        K_CF_NUMBER_SINT64,
                        &raw const value as *const c_void,
                    );
                    if !number.is_null() {
                        CFDictionarySetValue(dict, key, number);
                        CFRelease(number);
                    }
                };
                set(kIOSurfaceWidth, width as i64);
                set(kIOSurfaceHeight, height as i64);
                set(kIOSurfaceBytesPerElement, 4);
                set(kIOSurfaceBytesPerRow, bytes_per_row as i64);
                set(kIOSurfacePixelFormat, PIXEL_FORMAT_BGRA);
                set(
                    kIOSurfaceAllocSize,
                    (bytes_per_row * height as usize) as i64,
                );
                let raw = IOSurfaceCreate(dict);
                CFRelease(dict);
                if raw.is_null() {
                    return Err(TileError::IoSurface("IOSurfaceCreate").into());
                }
                let id = IOSurfaceGetID(raw);
                Ok(Self { raw, id })
            }
        }

        pub fn id(&self) -> u32 {
            self.id
        }

        /// Convert guest RGBA into this surface as BGRA under lock.
        pub fn write_bgra(&mut self, rgba: &[u8], width: u32, height: u32) -> Result<()> {
            // SAFETY: lock, write within bytes_per_row * height
            // (the alloc size we created it with), unlock.
            unsafe {
                if IOSurfaceLock(self.raw, 0, std::ptr::null_mut()) != 0 {
                    return Err(TileError::IoSurface("IOSurfaceLock").into());
                }
                let stride = IOSurfaceGetBytesPerRow(self.raw);
                let base = IOSurfaceGetBaseAddress(self.raw) as *mut u8;
                let result = if base.is_null() || stride < width as usize * 4 {
                    Err(TileError::IoSurface("base address").into())
                } else {
                    let dst = std::slice::from_raw_parts_mut(base, stride * height as usize);
                    rgba_to_bgra(rgba, width, height, dst, stride);
                    Ok(())
                };
                IOSurfaceUnlock(self.raw, 0, std::ptr::null_mut());
                result
            }
        }
    }

    impl Drop for Surface {
        fn drop(&mut self) {
            // SAFETY: balances the IOSurfaceCreate retain.
            unsafe { CFRelease(self.raw) }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;
    use std::net::TcpListener;

    #[test]
    fn rgba_becomes_bgra_with_stride() {
        // Red, green / blue, white at 2x2, padded stride.
        let rgba = vec![
            255, 0, 0, 255, 0, 255, 0, 255, //
            0, 0, 255, 255, 255, 255, 255, 255,
        ];
        let stride = 16;
        let mut dst = vec![0xEEu8; stride * 2];
        rgba_to_bgra(&rgba, 2, 2, &mut dst, stride);
        assert_eq!(&dst[0..8], &[0, 0, 255, 255, 0, 255, 0, 255]);
        assert_eq!(&dst[stride..stride + 8], &[255, 0, 0, 255, 255, 255, 255, 255]);
        assert!(dst[8..stride].iter().all(|b| *b == 0xEE), "padding untouched");
    }

    #[test]
    fn frame_line_shape() {
        assert_eq!(
            frame_message_json("studio-2", 777, 3, 1200, 1920, false),
            r#"{"kind":"soil","action":"frame","screen":"studio-2","iosurface_id":777,"number":3,"w":1200,"h":1920,"format":"bgra"}"#
        );
        assert!(frame_message_json("studio-2", 1, 1, 1200, 1920, true).contains("\"fake\":true"));
    }

    #[test]
    fn input_lines_parse() {
        match parse_input_line(
            r#"{"type":"key","key":"i","pressed":true,"shift":true,"control":false,"alt":false,"meta":true}"#,
        ) {
            Some(InputEvent::Key(k)) => {
                assert_eq!(k.key, "i");
                assert!(k.pressed && k.shift && k.meta && !k.control);
            }
            other => panic!("key: {other:?}"),
        }
        match parse_input_line(r#"{"type":"mouse","action":"down","x":600.0,"y":960.0,"button":1}"#) {
            Some(InputEvent::Button { x, y, button, pressed }) => {
                assert_eq!((x, y), (600.0, 960.0));
                assert_eq!(button, PointerButton::Left);
                assert!(pressed);
            }
            other => panic!("mouse: {other:?}"),
        }
        match parse_input_line(r#"{"type":"mouse","action":"move","x":1.5,"y":2.5,"button":0}"#) {
            Some(InputEvent::Moved { x, y }) => assert_eq!((x, y), (1.5, 2.5)),
            other => panic!("move: {other:?}"),
        }
        match parse_input_line(r#"{"type":"scroll","x":10.0,"y":20.0,"lines":3.0}"#) {
            Some(InputEvent::Scrolled { lines, .. }) => assert_eq!(lines, 3.0),
            other => panic!("scroll: {other:?}"),
        }
        assert!(parse_input_line(r#"{"type":"nope"}"#).is_none());
        assert!(parse_input_line("not json").is_none());
    }

    /// The headless frame proof: a 1200x1920 portrait frame through
    /// the fake sink to a fake 8919 hub, double-buffer ids flipping.
    #[test]
    fn fake_sink_presenter_emits_portrait_frames_to_fake_hub() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let (tx, rx) = std::sync::mpsc::channel::<String>();
        std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut buf = String::new();
            let mut chunk = [0u8; 4096];
            while buf.matches('\n').count() < 2 {
                let n = stream.read(&mut chunk).unwrap();
                if n == 0 {
                    break;
                }
                buf.push_str(&String::from_utf8_lossy(&chunk[..n]));
                let _ = stream.write_all(b"{\"ok\":true}\n");
            }
            tx.send(buf).unwrap();
        });

        let config = TileConfig {
            screen: "studio-2".into(),
            port,
            fake_sink: true,
        };
        let mut presenter = TilePresenter::new((1200, 1920), config).unwrap();
        assert_eq!(presenter.size(), (1200, 1920));
        // Cyan-on-black portrait frame, the Weeper empty-state shape.
        let mut rgba = vec![0u8; 1200 * 1920 * 4];
        for px in rgba.as_chunks_mut::<4>().0 {
            px.copy_from_slice(&[0x22, 0xD3, 0xEE, 255]);
        }
        for _ in 0..2 {
            presenter
                .present(CanvasFrame {
                    width: 1200,
                    height: 1920,
                    rgba: rgba.clone(),
                })
                .unwrap();
        }
        let received = rx.recv_timeout(Duration::from_secs(10)).unwrap();
        let lines: Vec<&str> = received.lines().collect();
        assert_eq!(lines.len(), 2, "{received}");
        assert_eq!(
            lines[0],
            r#"{"kind":"soil","action":"frame","screen":"studio-2","iosurface_id":1,"number":1,"w":1200,"h":1920,"format":"bgra","fake":true}"#
        );
        assert!(lines[1].contains("\"iosurface_id\":2"), "double buffer flips: {}", lines[1]);
        assert!(lines[1].contains("\"number\":2"));
    }

    #[cfg(not(target_os = "macos"))]
    #[test]
    fn non_macos_without_fake_sink_is_a_typed_error() {
        let config = TileConfig {
            screen: "studio-2".into(),
            port: 8919,
            fake_sink: false,
        };
        let mut presenter = TilePresenter::new((1200, 1920), config).unwrap();
        let err = presenter
            .present(CanvasFrame {
                width: 1200,
                height: 1920,
                rgba: vec![0u8; 1200 * 1920 * 4],
            })
            .unwrap_err();
        assert!(
            err.downcast_ref::<TileError>()
                .is_some_and(|e| matches!(e, TileError::UnsupportedPlatform)),
            "{err:#}"
        );
    }
}
