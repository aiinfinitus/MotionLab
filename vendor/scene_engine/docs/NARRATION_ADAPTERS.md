# Narration Provider Adapters — Phase 8D

Provider-neutral boundary between speech/alignment providers and the ASM
contracts. Phase 8D defines **how providers plug in** — it ships no real
provider, no network calls, no API keys, no SDKs.

## Two workflows, two adapter families

```
A. TTS                       B. Imported audio
NarrationScript              NarrationScript + audio file
   ↓ NarrationTtsAdapter        ↓ NarrationAlignmentAdapter
audio + provider timing        provider timing
   ↓ normalizeProviderTiming      ↓ normalizeProviderTiming
ASMNarrationTiming v1          ASMNarrationTiming v1
   ↓ Phase 8C probe               ↓ Phase 8C probe
ASMNarrationAudioAttach.       ASMNarrationAudioAttachment
```

Provider-specific schemas never enter SceneSpec, NarrationTiming,
SyncPlan, AudioAttachment, the timeline, or the renderer.

## NarrationScript (speech input)

```ts
interface NarrationScript {
  scene_id: string;
  language?: string;          // BCP-47-like
  segments: { id: string; text: string }[];
}
```

Speech content only — no element ids, no animations. Text is the
authority: adapters never rewrite, summarize, or translate it.
`requireNarrationScript` validates structure;
`sha256NarrationScript` gives canonical input identity.

## Capabilities — declared, never inferred

```ts
interface NarrationAdapterCapabilities {
  supports_tts?: boolean;
  supports_alignment?: boolean;
  supports_segment_timestamps: boolean;
  supports_word_timestamps: boolean;
  supports_character_timestamps?: boolean;
  supported_languages?: readonly string[]; // absent = arbitrary
  supports_voice_selection?: boolean;
  returns_encoded_audio?: boolean;
  returns_pcm_audio?: boolean;
}
```

`assertTtsCapabilities` / `assertAlignmentCapabilities` run **before**
the provider is invoked: a `word`-precision request against a
segment-only adapter fails fast with `NARRATION_ADAPTER_UNSUPPORTED_CAPABILITY`;
a language outside a declared set fails with
`NARRATION_ADAPTER_UNSUPPORTED_LANGUAGE`. No silent degradation.

## Adapter interfaces

```ts
interface NarrationTtsAdapter<TOptions> {
  adapter_id: string;            // runtime/diagnostic identity
  adapter_version: string;
  capabilities: NarrationAdapterCapabilities;
  synthesize(request: NarrationTtsRequest,
             opts?: { signal?: AbortSignal; adapterOptions?: TOptions })
    : Promise<TtsProviderResult>;
}

interface NarrationAlignmentAdapter<TOptions> {
  adapter_id; adapter_version; capabilities;
  align(request: NarrationAlignmentRequest, opts?): Promise<AlignmentProviderResult>;
}
```

`AbortSignal` supported (no custom cancellation); timeouts/retries are
caller/provider concerns, not hardcoded in the core.

## Provider result → normalization

Transient neutral timing (`ProviderTimingResult`): `unit` may be
`seconds` | `milliseconds` | `samples` (declared; samples need
`sample_rate_hz`). `normalizeProviderTiming` converts to integer ms
(`Math.round`), associates provider segments to script segments
deterministically — explicit `segment_id`, else `segment_index`, else
positional order **only when counts match** — and preserves gaps,
leading silence, trailing silence, and provider word tokens verbatim
(punctuation, contractions, Unicode, emoji).

Invalid output is rejected, never repaired: negative/NaN/∞ times,
`end < start`, ambiguous/duplicate mappings, words outside segment bounds.

## Pipeline (`generateNarrationFromTts` / `attachNarrationFromAlignment`)

1. validate script → capability gate → abort check
2. adapter call (provider errors sanitized → `NARRATION_ADAPTER_PROVIDER_ERROR`)
3. audio materialized (file path or bytes → staging `workDir`)
4. timing normalized → `validateNarrationTiming` (existing authority)
5. Phase 8C: `inspectNarrationAudio` → `createNarrationAudioAttachment`
6. `compareAudioToNarrationDuration` — `MISMATCH` → reject
   (`NARRATION_ADAPTER_DURATION_MISMATCH`)
7. `verifyNarrationAudioAttachment` — strict 8C verification
8. optional `persistTo`: temporary audio promoted atomically
   (copy → rename); otherwise ownership rules apply

Ownership: `adapter_temporary` files are deleted on failure and promoted
on success; `caller_provided` files are never touched; `persisted` means
the adapter already wrote the final location.

## Reproducibility

Normalization is deterministic: same provider result → same
NarrationTiming bytes/hash, cross-process. Provider generation itself is
not required to be byte-deterministic — the contract pins whatever bytes
were actually produced via `audio_sha256`.

## Future real providers (Phase 8E+, not implemented)

A real adapter is a thin file implementing the public interface outside
or inside the repo:

```ts
const openAiTts: NarrationTtsAdapter<{model: string}> = {
  adapter_id: "openai-tts", adapter_version: "1.x",
  capabilities: { supports_tts: true, supports_segment_timestamps: true,
                  supports_word_timestamps: false /* check provider docs */ },
  async synthesize(req, opts) {
    // call provider API → audio file + provider timing
    // map provider timing → ProviderTimingResult (unit declared)
  },
};
```

A Whisper-style aligner implements `NarrationAlignmentAdapter` the same
way: probe the given audio, return segment/word timing in the declared
unit. Do not claim capabilities a provider does not actually expose —
the capability gate exists so callers fail fast instead of silently
degrading to segment-only timing.

## Test boundary

`tests/narration-adapters.test.ts` contains test-only deterministic
adapters (`mock-tone-tts`, `mock-even-aligner`) that emit tone WAVs —
not speech. They exercise the full pipeline without network. They are
not product TTS and are not exported as such.
