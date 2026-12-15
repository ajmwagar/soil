# Artifact workspace + composition presets + resource conversation/RoE — 2026-12-15

Actor: delegated Hysteresis/Soil slice. Canonical tasks: `artifact-workspace-composition-presets-1215`, `resource-conversation-multiplayer-roe-1215`.

## Delivery

- Soil PR: https://github.com/ajmwagar/soil/pull/93 — branch `feat/artifact-conversation-contracts-1215` head `b808862362d0efea470431ca46277c159cd9bc0b` onto `release/tend-runtime-journals-1211-codeonly`.
- Host-free tests: 24 pass (`scripts/test-artifact-conversation.sh`): 10 Hysteresis policy + 6 artifact/composition + 8 conversation/RoE; added to `scripts/run-core-tests.sh`.
- Disposable Surf + canonical Records qualification: 35/35 assertions pass, actual Servo browser sessions, synthetic CSV/doc/site/image fixtures, canonical `fungos.conversation/thread@1`/`message@1` Records in an isolated temp SQLite store and `fpl.hysteresis.side-preference@1`.
- Receipt JSON: `docs/receipts/artifact-conversation-1215/receipt.json` (`ok=True`, 7 messages).
- Native interaction proof: Canvas `b21073d` headless isolated run at side-right/side-left/back with live Studio PID 69845 and workspace SHA `c0f5e950…` unchanged, `live_sockets_touched=false`, bad frames 0 (`native/out/`).
- No live Calloway files/routes/auth, live Studio UI, TV or storage/asset-library work were modified. Calloway coordination notes were added in Marbles and documented gaps are in `docs/artifact-composition-conversation.md`.

## Surf assertions proven

- `agentPromptCarriesSenderScopeNoFounderAuthority`: True
- `artifactCsvTable`: True
- `artifactInspectorHeaderAndClose`: True
- `artifactPermissionScoped`: True
- `artifactRightDefault`: True
- `attachmentOpensInspectorByRevisionCid`: True
- `bobIndependentDefaultRight`: True
- `bobSeesHumanChatWithoutAgent`: True
- `canonicalRecordsUsed`: True
- `clickableAttachmentThumbs`: True
- `collaboratorRequestSucceeds`: True
- `collapseControls`: True
- `cosEscalatesToOwner`: True
- `cosRequiresApproval`: True
- `directorJoinsFirstClassSeesHistory`: True
- `directorTargetedRequestRoutes`: True
- `humanChatNoAgent`: True
- `liveDeltaUpdatesInspector`: True
- `mobileLayout`: True
- `nativeEditableViewer`: True
- `openByCidRevision`: True
- `promptProvenanceExplicit`: True
- `reconnectPreservesAuthorship`: True
- `resizePersists`: True
- `sharedWidgetsAcrossPresets`: True
- `sharedWidgetsChatAndInspector`: True
- `sidePreferencePersistedPerPrincipal`: True
- `sitePreviewPresetSharedWidgets`: True
- `swapPreservesFocusAndDraft`: True
- `swapSideRightToLeft`: True
- `unauthorizedInterruptDenied`: True
- `unauthorizedPublishDenied`: True
- `unrelatedTenantBrowserDenied`: True
- `unrelatedTenantDenied`: True
- `workerSeesLiveRequest`: True

## Screenshots (actual Servo window captures)

- `001-artifact-right-initial.png` — 226802 bytes, sha256 `972367e49e9f5bba9901f5c36be6ec89da78738f840ff872bfd40eff67ff9ff0`
- `002-artifact-left-swapped.png` — 227311 bytes, sha256 `3fc6b342457025ea74f2d00ce646dda6934c14352d3bdc8fcaae45aa0c90b122`
- `003-artifact-document-editable.png` — 197243 bytes, sha256 `f0277191afea89924b0914d2d9d206942d1e2e652945d3e6a4352c621c9f01a0`
- `004-artifact-live-delta-desktop.png` — 232036 bytes, sha256 `b0b34397b63457b0b6b022582273ce91454668e90d7c11cb9ad440d919fa3a49`
- `005-artifact-mobile-narrow.png` — 146880 bytes, sha256 `d860ba3f39692e836562dcd33ccccb464e4d9bbc9e286f96500c3c668ff3eb13`
- `006-conversation-alice-human-chat.png` — 294074 bytes, sha256 `bafbf81e4be54dc969cb310d3ecf7b19fe8f1a3548781e91338a59ae92372774`
- `007-conversation-request-director.png` — 264409 bytes, sha256 `0a172fedc6ad3d2ba63d4575785232005b50decb88391f0a2e51d80f9ef1dd89`
- `008-conversation-worker-sees-request.png` — 259264 bytes, sha256 `cdf12bea7f4c582180e3c648bd0bc979929f269ce4e67a9601825b96d4edff5a`
- `009-conversation-unauthorized-denied.png` — 275896 bytes, sha256 `d141155d420d23b98c12c6403aa5b75f4001298f68f9a71fd410e74b7f8d5f65`
- `010-conversation-reconnect-bob.png` — 315274 bytes, sha256 `dbe04ed5cfb78d04a9eae41cb7a33e1bdb63b7c82e7c86430b600b137ff0b45b`
- `011-conversation-cos-owner-escalation.png` — 288580 bytes, sha256 `1186f98e530fab43028c6c2c25cc6db9c3ac036bfb0724461a38735f5ecad5dc`
- `012-conversation-unrelated-tenant-denied.png` — 125543 bytes, sha256 `51963cc147f68edf4a449ce3b01344d81046e2662513a8d612bd2ba81318b4ab`
- `013-preset-customer-dashboard.png` — 314577 bytes, sha256 `4929a7412860909f7cf2a3ef3296aea5956983e11b2c601b8d04eab0b4da1a4c`
- `014-preset-site-preview-agent.png` — 244886 bytes, sha256 `740067962b860edfdedc628e75f2359c52cf7380a8a5f6eb65e0998197c86450`

## Primitive gaps / coordination

- Canonical Rust `soil-conversation` structs need typed resource binding/visibility/kind/CAS/idempotency fields; qualification stores extended fields under canonical record schemas.
- Calloway `fix/calloway-agent-rail-1215` still has per-app SSE chat and localStorage rail prefs; converge incrementally to shared Conversation widget + `artifact/side-preference` Records persistence + Hysteresis/Canvas chrome without breaking existing deployed routes/auth.
- `previews.fpl.dev` preset routing/deployment not changed; this slice supplies Soil composition presets/Mu widgets and qualification app.
- Qualification uses bounded polling; Unibus change notifications and native Theseus session attach/steer are not wired here. Interrupt remains a separate policy permission.
