# Execution status: canonical Play/Resume + shared content seams

Date: 2026-12-13 UTC. This records what was executed, not another design pass.
No Neo access. No external tracker account or write was made.

## Shipped/qualified

- **Canvas Play/Resume** source: `TvActivity` tracks per-game last-played and
  shows `Play`/`Resume` in the game footer (`fb4d198` on the UX branch,
  `3cbb73f` on the APK branch).
- **FireTV APK** `0.1.70-playresume` installed; canonical Games workspace with
  `Space Game`/`Play` imported through the revision-bound control endpoint.
  Screenshot: `artifacts/canvas/arcade/play-resume-games-20261212.png`
  (`blake3:428db483…`).
- **Actual FireTV stream**: one-PIN pairing to the arcade instance at
  `192.168.2.67:48999`; `h264_nvenc`, 7,308,000 bps, 1 client; Cemu title visible
  on the FireTV. Screenshot:
  `artifacts/canvas/arcade/play-resume-cemu-stream-20261212.png`
  (`blake3:ac862dea…`).
- **Audio**: `sink-sunshine-stereo.monitor`, mean `-14.6 dB`, max `-1.5 dB`,
  non-silent.
- **Controller**: Cemu Input Settings accepted `SDLController`/`X360 Controller`
  with the scoped transient pad; mappings populated. No gameplay frame is
  claimed: Cemu had no persisted profile and the process/stream ended.
- **Shared content seams**: `soil:content`/`soil:tracker` WIT, provider-neutral
  VFS/Records manifest example, Letterboxd export importer, and no-account
  Open Library/MusicBrainz live adapters are implemented in this branch
  (`dc1539f`, `9d46582`). They are not yet the live FireTV catalog source.

## Exact blockers

1. Moonlight `Game` activity is not exported; Canvas Play opens `PcView`. A
   direct game intent needs an exported Moonlight path or a host app-launch
   bridge.
2. Sunshine's app-launch context did not execute the Cemu app; the qualified
   stream used the host Desktop surface with Cemu already running.
3. Cemu controller mapping must be saved as a profile before launch; the
   in-memory mapping was lost with the process.
4. FireTV remote input is not forwarded by Moonlight's default path.
5. Typed-resolve Rust APK build is blocked by the local `gfx` checkout missing
   `fpl_gfx::voice_popup`; the shipped APK uses the old JNI baseline.
6. The live Canvas shell still reads the arcade workspace; wiring it to the
   shared `soil:content` catalog is the next integration step.

## Preservation

Founder Sunshine PID `5053` was not signalled; no founder stream was started or
stopped. Cemu saves (`mlc01`) were not modified. GPU passthrough unchanged.
The arcade test instance and Xvfb were stopped after qualification.
