export * from "./schema/types.js";
export * from "./schema/errors.js";
export {
  validateSceneSpec,
  parseAndValidateSceneSpec,
  validateThemeSpec,
  canonicalizeSceneSpec,
  sha256SceneSpec,
  secondsToFrame,
  MAX_SPEC_BYTES,
} from "./schema/validator.js";
export { LAYOUT_SLOTS } from "./schema/semantic-validator.js";

export * from "./renderer/errors.js";
export { MIN_FONT_PX } from "./renderer/plan-builder.js";
export type { RenderPlan, PlanNode } from "./renderer/plan-builder.js";
export { resolveTheme, listBuiltinThemes, PRIMARY_FONT_STACK } from "./renderer/theme-resolver.js";
export { resolveLayout } from "./renderer/layout-resolver.js";
export type {
  ResolvedLayout,
  ResolvedElement,
  Placement,
  LayoutDiagnostic,
  LayoutDiagnosticCode,
  Decoration,
} from "./renderer/layout-resolver.js";
export { PRIORITY, priorityOf } from "./renderer/priority.js";
export type { PriorityClass } from "./renderer/priority.js";
export { spacingScale, safeMargin } from "./renderer/spacing.js";
export type { SpacingScale } from "./renderer/spacing.js";
export { roleTypography, estimateTextWidth, estimateTextHeight } from "./renderer/typography.js";
export type { RoleTypography } from "./renderer/typography.js";
export { listBuiltinIcons } from "./renderer/asset-resolver.js";
export { renderStaticScene, canonicalizeLayout } from "./renderer/static-renderer.js";
export type {
  StaticRenderOptions,
  StaticSceneRender,
} from "./renderer/static-renderer.js";
export {
  renderSceneToPng,
  renderSpecFileToPng,
  renderSceneAtFrame,
  renderSceneAtTime,
} from "./preview/static-preview.js";
export type {
  RenderPngOptions,
  RenderPngResult,
} from "./preview/static-preview.js";
export { compileTimeline } from "./anim/compiler.js";
export type {
  CompiledAnimation,
  CompiledTimeline,
  TargetTrack,
} from "./anim/compiler.js";
export {
  computeFrameState,
  timeToFrame,
  canonicalizeFrameState,
} from "./anim/frame-state.js";
export type { FrameState, TargetState } from "./anim/frame-state.js";
export { easeProgress } from "./anim/easing.js";
export { EFFECT_CHANNELS } from "./anim/channels.js";
export type { Channel } from "./anim/channels.js";
export {
  getBrowserSession,
  closeBrowserSession,
  launchOwnedBrowserSession,
  closeBrowserBounded,
  captureSceneHtml,
  BROWSER_CLOSE_TIMEOUT_MS,
} from "./browser/render-page.js";
export type {
  BrowserSession,
  BrowserCloseReport,
  RenderAudit,
  CaptureResult,
  CaptureOptions,
} from "./browser/render-page.js";
export {
  processTable,
  descendantsOf,
  playwrightDescendants,
  killProcessTree,
} from "./browser/process-tree.js";
export type { ProcessEntry } from "./browser/process-tree.js";
export {
  captureSceneFrames,
  frameFileName,
  pngDimensions,
  AUTHORITATIVE_CHROMIUM_VERSION,
  AUTHORITATIVE_PLAYWRIGHT_VERSION,
  FRAME_SEQUENCE_FORMAT,
  FRAME_SEQUENCE_VERSION,
  CAPTURE_TMP_SUFFIX,
} from "./capture/frame-sequence.js";
export type {
  CaptureSceneFramesOptions,
  CaptureSceneFramesResult,
  CaptureTimings,
  CaptureCleanup,
  BrowserRef,
  FrameRecord,
  FrameSequenceManifest,
} from "./capture/frame-sequence.js";
export { CaptureError, CAPTURE_ERROR_CODES } from "./capture/errors.js";
export type { CaptureErrorCode } from "./capture/errors.js";
export {
  encodeFrameSequence,
  ENCODE_PROFILE_ID,
  VIDEO_MANIFEST_FORMAT,
  VIDEO_MANIFEST_VERSION,
} from "./video/encoder.js";
export type {
  EncodeFrameSequenceOptions,
  EncodeResult,
  EncodedVideoManifest,
} from "./video/encoder.js";
export { probeVideo, assertProbeContract } from "./video/probe.js";
export type { VideoProbe } from "./video/probe.js";
export { VideoError, VIDEO_ERROR_CODES } from "./video/errors.js";
export type { VideoErrorCode } from "./video/errors.js";
export {
  exportAnimatedScenePackage,
  inspectAnimatedScenePackage,
  PACKAGE_FORMAT,
  PACKAGE_VERSION,
  PACKAGE_MANIFEST_NAME,
  PACKAGE_SCENES_DIR,
  PACKAGE_MAX_SCENES,
  PACKAGE_MAX_PRODUCER_LEN,
  PACKAGE_MAX_SCENE_ID_LEN,
  PACKAGE_MAX_TITLE_LEN,
  DEFAULT_PRODUCER,
} from "./scene-package/exporter.js";
export type {
  ExportSceneInput,
  ExportPackageInput,
  ExportPackageOptions,
  PackagedScene,
  PackageExportResult,
  PackageInspection,
} from "./scene-package/exporter.js";
export { PackageError, PACKAGE_ERROR_CODES } from "./scene-package/errors.js";
export type { PackageErrorCode } from "./scene-package/errors.js";
export {
  exportAnimatedScenePackageV2,
  inspectAnimatedScenePackageV2,
  PACKAGE_VERSION_V2,
  PACKAGE_NARRATION_DIR,
  PACKAGE_AUDIO_EXTENSIONS,
  PACKAGE_TIMING_SUFFIX,
  PACKAGE_ATTACHMENT_SUFFIX,
  PACKAGE_DURATION_FRAME_TOLERANCE_MS,
} from "./scene-package/exporter-v2.js";
export type {
  ExportNarrationInput,
  ExportSceneInputV2,
  ExportPackageInputV2,
  ExportPackageOptionsV2,
  PackagedNarration,
  PackagedSceneV2,
  PackageExportResultV2,
  PackageInspectionV2,
} from "./scene-package/exporter-v2.js";

export {
  NARRATION_FORMAT,
  NARRATION_VERSION,
  NARRATION_SOURCES,
} from "./narration/types.js";
export type {
  NarrationTiming,
  NarrationSegment,
  NarrationWord,
  NarrationSource,
} from "./narration/types.js";
export {
  NARRATION_ERROR_CODES,
  NarrationValidationError,
} from "./narration/errors.js";
export type {
  NarrationErrorCode,
  NarrationIssue,
  NarrationValidationResult,
} from "./narration/errors.js";
export {
  validateNarrationTiming,
  parseNarrationTiming,
  MAX_NARRATION_BYTES,
  MAX_NARRATION_DURATION_MS,
  MAX_NARRATION_SEGMENTS,
  MAX_NARRATION_WORDS_PER_SEGMENT,
  MAX_NARRATION_TEXT_CHARS,
  MAX_NARRATION_WORD_CHARS,
} from "./narration/validator.js";
export {
  canonicalizeNarrationTiming,
  sha256NarrationTiming,
  stableStringify,
} from "./narration/canonical.js";
export {
  secondsToMs,
  msToSeconds,
  segmentDurationMs,
  makeSegmentId,
  getSegmentById,
  segmentAtTime,
  segmentsInRange,
  gapBeforeMs,
  gapAfterMs,
  narrationPauses,
  narrationCoverage,
  compareNarrationToSceneDuration,
} from "./narration/timing.js";
export type {
  NarrationPause,
  NarrationCoverage,
  NarrationSceneDurationRelation,
} from "./narration/timing.js";
export { loadNarrationTiming, writeNarrationTiming } from "./narration/io.js";

export {
  SYNC_FORMAT,
  SYNC_VERSION,
  SYNC_TIMING_MODES,
  SYNC_SEQUENCES,
} from "./sync/types.js";
export type {
  NarrationSyncPlan,
  SyncBinding,
  SyncAction,
  SyncTimingMode,
  SyncSequence,
} from "./sync/types.js";
export { SYNC_ERROR_CODES, SyncError, SYNC_DIAGNOSTIC_CODES } from "./sync/errors.js";
export type {
  SyncErrorCode,
  SyncIssue,
  SyncValidationResult,
  SyncDiagnosticCode,
  SyncDiagnostic,
} from "./sync/errors.js";
export {
  validateNarrationSyncPlan,
  parseNarrationSyncPlan,
  MAX_SYNC_PLAN_BYTES,
} from "./sync/validator.js";
export {
  compileNarrationSync,
  actionsForSegment,
  actionsAtNarrationTime,
  MIN_EFFECT_DURATION_MS,
  DEFAULT_MODE_BY_EFFECT,
  SYNC_POSITIONAL_FRACTION,
} from "./sync/compiler.js";
export type { SyncedAction, NarrationSyncResult } from "./sync/compiler.js";
export {
  canonicalizeNarrationSyncPlan,
  sha256NarrationSyncPlan,
  canonicalizeSyncActions,
  stableStringifySync,
} from "./sync/canonical.js";
export { loadNarrationSyncPlan, writeNarrationSyncPlan } from "./sync/io.js";

export {
  NARRATION_AUDIO_FORMAT,
  NARRATION_AUDIO_VERSION,
  DEFAULT_AUDIO_TOLERANCE_MS,
  MAX_AUDIO_TOLERANCE_MS,
} from "./narration/audio/types.js";
export type {
  NarrationAudioAttachment,
  NarrationAudioMedia,
  NarrationAudioInspection,
  AudioDurationComparison,
  AudioDurationStatus,
} from "./narration/audio/types.js";
export {
  NARRATION_AUDIO_ERROR_CODES,
  NarrationAudioValidationError,
} from "./narration/audio/errors.js";
export type {
  NarrationAudioErrorCode,
  NarrationAudioIssue,
  NarrationAudioValidationResult,
} from "./narration/audio/errors.js";
export {
  validateNarrationAudioAttachment,
  parseNarrationAudioAttachment,
  MAX_NARRATION_AUDIO_ATTACHMENT_BYTES,
  MAX_AUDIO_SAMPLE_RATE_HZ,
  MAX_AUDIO_CHANNELS,
} from "./narration/audio/validator.js";
export {
  canonicalizeNarrationAudioAttachment,
  sha256NarrationAudioAttachment,
} from "./narration/audio/canonical.js";
export {
  inspectNarrationAudio,
  interpretAudioProbeOutput,
  hashFileSha256,
} from "./narration/audio/probe.js";
export {
  createNarrationAudioAttachment,
  verifyNarrationAudioAttachment,
  verifyDurationCompatibility,
  compareAudioToNarrationDuration,
} from "./narration/audio/attachment.js";
export type {
  NarrationAudioVerifyOptions,
  NarrationAudioVerification,
} from "./narration/audio/attachment.js";
export {
  loadNarrationAudioAttachment,
  writeNarrationAudioAttachment,
} from "./narration/audio/io.js";

export type {
  NarrationScript,
  NarrationScriptSegment,
  NarrationAdapterCapabilities,
  NarrationTimingPrecision,
  ProviderTimeUnit,
  ProviderTimingWord,
  ProviderTimingSegment,
  ProviderTimingResult,
  NarrationAudioOwnership,
  NarrationAdapterAudio,
  TtsProviderResult,
  AlignmentProviderResult,
  NarrationAdapterCallOptions,
  NarrationTtsRequest,
  NarrationAlignmentRequest,
  NarrationTtsAdapter,
  NarrationAlignmentAdapter,
  NarrationGenerationResult,
} from "./narration/adapters/types.js";
export {
  NARRATION_ADAPTER_ERROR_CODES,
  NarrationAdapterError,
} from "./narration/adapters/errors.js";
export type {
  NarrationAdapterErrorCode,
  NarrationAdapterIssue,
  NarrationAdapterValidationResult,
} from "./narration/adapters/errors.js";
export {
  requireNarrationScript,
  canonicalizeNarrationScript,
  sha256NarrationScript,
  MAX_SCRIPT_SEGMENTS,
  MAX_SCRIPT_SEGMENT_TEXT_CHARS,
} from "./narration/adapters/script.js";
export {
  assertTtsCapabilities,
  assertAlignmentCapabilities,
} from "./narration/adapters/capabilities.js";
export { normalizeProviderTiming } from "./narration/adapters/normalize.js";
export {
  generateNarrationFromTts,
  attachNarrationFromAlignment,
} from "./narration/adapters/bundle.js";
export type { NarrationPipelineOptions } from "./narration/adapters/bundle.js";

// Host orchestration (Phase 9C2) — stable machine boundary used by
// embedding products (e.g. AnimatedSlidesMaker) via process invocation.
export {
  ORCHESTRATION_PROTOCOL,
  ORCHESTRATION_VERSION,
  ORCH_EXIT,
  OrchestrationError,
} from "./orchestration/protocol.js";
export type {
  OrchestrationErrorKind,
  OrchestrationRuntime,
  GenerateNarratedSceneRequest,
  DescribeProvidersRequest,
  ProgressEvent,
  GenerateResultOk,
  OrchestrationResultError,
  ProviderVoiceInfo,
  ProviderDescription,
  DescribeResultOk,
} from "./orchestration/protocol.js";
export {
  parseGenerateRequest,
  parseDescribeRequest,
  parseRequestJson,
} from "./orchestration/request.js";
export { generateNarratedScene } from "./orchestration/generate.js";
export type { GenerateOptions } from "./orchestration/generate.js";
export {
  describeProviders,
  createTtsAdapter,
  TTS_PROVIDER_IDS,
  isTtsProviderId,
} from "./orchestration/providers.js";

// Real provider adapters (Phase 8D1) — provider-specific code stays
// isolated here; core contracts remain provider-neutral.
export {
  MicrosoftEdgeTtsAdapter,
} from "./narration/adapters/real/edge.js";
export type {
  EdgeTtsAdapterConfig,
  EdgeTtsCallOptions,
  NarrationAdapterAvailability,
} from "./narration/adapters/real/edge.js";
export {
  KokoroOnnxTtsAdapter,
  KOKORO_VOICES,
} from "./narration/adapters/real/kokoro.js";
export type {
  KokoroTtsAdapterConfig,
  KokoroTtsCallOptions,
} from "./narration/adapters/real/kokoro.js";

export { EFFECT_TARGET_TYPES } from "./anim/compiler.js";
export { resolveVisualTokens } from "./renderer/theme-resolver.js";
export type { ThemeSpec, ResolvedTheme, ThemeTokens } from "./renderer/theme-resolver.js";
export { builtinIcon } from "./visual/icons.js";
export type { BuiltinIcon } from "./visual/icons.js";
export {
  relativeLuminance,
  contrastRatio,
  passesNormalText,
  passesLargeText,
  chooseReadableTextColor,
} from "./visual/contrast.js";
export {
  n, roundedRectD, capsuleD, hexD, diamondD, ellipseD, ringD, arcD,
  arrowheadD, chamberD, bracketD, layerSlabD, axisD, checkpointD,
  terminalD, waveD, forkD,
} from "./visual/diagram/paths.js";
export type {
  ComposeCtx, Variant, NodeKind, VariantPaint, SvgPathSpec, TextSpec,
  NodeSpec, EmittedNode, ComposeSceneOpts,
} from "./visual/diagram/compose.js";
export {
  makeCtx, variantPaint, emitSvg, emitText, emitIcon, emitConnector,
  emitGroup, nodeBodyPaths, emitNode, estTextBox, emitChamber, emitRing,
  arrowheadPath, composeScene,
} from "./visual/diagram/compose.js";
export type {
  NodeInput, BuiltRef, CycleModel, HierNode, HierarchyModel,
  RadialModel, LayeredModel, SystemMapModel, AnnotatedCallout,
  AnnotatedObjectModel, CauseEffectModel, ComparisonMapModel,
  ContinuumModel, PathwayModel,
} from "./visual/diagram/compositions.js";
export {
  buildCycle, buildHierarchy, buildRadial, buildLayered, buildSystemMap,
  buildAnnotatedObject, buildCauseEffect, buildComparisonMap,
  buildContinuum, buildPathway, emitBracket, emitZone,
} from "./visual/diagram/compositions.js";
