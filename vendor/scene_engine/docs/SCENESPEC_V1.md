# SceneSpec v1 — Contract

Canonical schema: `schemas/scene-spec-v1.schema.json` (JSON Schema 2020-12).
Validation: `validateSceneSpec` / `parseAndValidateSceneSpec` in `src/schema`.

## Root fields (all required)

| Field | Type | Constraint |
|---|---|---|
| `schema_version` | const `1` | |
| `scene_id` | string | 1–64 chars, `[A-Za-z0-9_.-]+` |
| `canvas` | `{width, height}` | int; 320–3840 × 240–2160 |
| `fps` | enum | `24, 25, 30, 50, 60` |
| `duration_sec` | number | `0 < d ≤ 120` |
| `theme` | string | theme name (`[A-Za-z0-9_-]+`) |
| `theme_overrides` | object | optional; `palette` restricted to the 7 ThemeSpec palette keys, `fonts.<role>.size_scale` (0<s≤4) for the 7 font roles — nothing else |
| `background` | object | `{type:"solid", value:color}` — solid only in v1 |
| `layout` | object | `{type, slots}` — see presets below |
| `elements` | array | ≤ 100, discriminated union on `type` |
| `animations` | array | ≤ 200 |
| `assets` | array | ≤ 100 AssetRef |
| `metadata` | object | `title/description/tags`; non-runtime |

Strict keys: every structural object rejects unknown properties
(`additionalProperties:false` / `unevaluatedProperties:false`).

## Elements

9 `type` discriminants: `text`, `image`, `shape`, `svg`, `icon`,
`arrow`, `connector`, `chart`, `group` (`arrow` and `connector` are
distinct discriminants sharing one schema family).

Base fields (optional unless noted): `id` (required, unique,
`[A-Za-z0-9_.-]+`), `slot`, `z_index` (−1000..1000, default 0),
`visibility` (`visible|hidden`, default `visible`), `position`
(`{mode:slot}` | `{mode:relative,x,y∈[0,1]}` | `{mode:absolute,x,y≥0}`),
`style` (`opacity` only in v1).

| type | Key fields |
|---|---|
| `text` | `content` (plain text ≤2000), `role` (title/subtitle/body/caption/label/quote/number), `fit` (shrink/ellipsis/error), font_family/font_size/font_weight/line_height/align/color/max_lines |
| `image` | `asset_id` (required), `fit` (contain/cover), crop, mask (none/circle/rounded), border_radius, opacity |
| `shape` | `shape` (rect/rounded_rect/circle/ellipse/line), fill/stroke/stroke_width |
| `svg` | `viewBox`, `paths[]` `{d, fill, stroke, stroke_width}` — declarative data only, never markup |
| `icon` | `asset_id` (builtin_icon or generated_svg), size, color |
| `arrow`/`connector` | `from`/`to` `{element, anchor}`; `kind` (straight/elbow/curve); `marker` (arrow/dot/none); stroke |
| `chart` | `chart` (bar/line/donut/progress/big_number), `labels[]`, `series[{name,values}]`, axis/legend/format. `progress`/`big_number` take exactly one value per series; `progress` values must be normalized 0..1 |
| `group` | `children[]` (element ids), `layout` (stack/hstack/free), gap/padding/align |

### Text contract

`content` is plain text. `<`, `>`, `&`, quotes are legal characters —
the renderer must inject via `textContent`, never `innerHTML`.

## Layout presets → slots

| layout | required slots | optional |
|---|---|---|
| `title_center` | title | — |
| `title_visual` | title, visual | — |
| `split` | left, right | — |
| `comparison` | left, right | labels |
| `timeline` | events | title |
| `process` | steps | title |
| `statistic` | stat | label |
| `quote` | quote | attribution |
| `diagram` | main | — |
| `image_focus` | image | caption |
| `three_column` | left, center, right | — |

`layout.slots` is the authority for placement. Every element must be
reachable exactly once: either a direct slot member or a group child
of a slotted group. `element.slot` is optional and must match.

## Animations

`{id, target, effect, start_sec, duration_sec, easing?, params?}`.
Effects: `fade_in/out/up/down`, `slide_left/right`, `scale_in/out`,
`draw`, `reveal`, `typewriter`, `count_up`, `path_motion`.
Easing whitelist: `linear`, `ease`, `ease_in`, `ease_out`, `ease_in_out`.

Effect params (strict per effect):
- `fade_*`/`slide_*`: `distance_px`
- `scale_*`: `scale_from` (+`distance_px` unused)
- `draw`: `direction: forward|reverse`
- `reveal`: `direction: left|right|up|down` (required)
- `count_up`: `from`, `to` (required), `decimals`, `prefix`, `suffix`
- `path_motion`: `d` (required path data), `rotate`
- `typewriter`: no params

Timing: `start ≥ 0`, `duration > 0`, `start+duration ≤ duration_sec`
(tolerance 1e-9). Overlaps allowed. Frame mapping:
`frame = round(sec × fps)` — see `secondsToFrame`.

## Assets

`{asset_id, type, ref, mime, sha256?}`. Types: `local_file`,
`generated_image`, `generated_svg`, `builtin_icon`. `generated_*` means
produced upstream — the engine never generates images.

`ref` safety: relative path only for local/generated; logical id for
`builtin_icon`. Rejected: `http(s)://`, `file:`, `\\UNC`, drive letters,
POSIX absolute, `~`, `..` traversal, ASCII control chars (U+0000–U+001F,
U+007F), and segments with trailing `.` or space (Windows). Internal
spaces (`my image.png`) remain valid. `ref` is a filesystem-relative
logical path, never a URL — percent-encoding is NOT decoded at the
SceneSpec layer (`%2e%2e` is literal text). MIME whitelist:
png/jpeg/webp/svg.

## Validation result

`{ok:true,value:SceneSpec}` or `{ok:false,errors:[{code,path,message}]}`.
Stable codes: `SCHEMA_INVALID`, `SPEC_NOT_OBJECT`, `SPEC_TOO_LARGE`,
`SPEC_PARSE_ERROR`, `DUPLICATE_*`, `UNKNOWN_*_REF`, `UNKNOWN_SLOT_NAME`,
`MISSING_REQUIRED_SLOT`, `SLOT_MEMBERSHIP`, `GROUP_*`,
`CONNECTOR_SELF_REF`, `TIMING_OUT_OF_BOUNDS`, `TEXT_TOO_LONG`,
`LIMIT_EXCEEDED`, `PATH_UNSAFE`, `ASSET_TYPE_MISMATCH`, `EFFECT_PARAMS`,
`CHART_DATA_MISMATCH`.

## Not in v1

Gradients, video elements, 3D/WebGL, arbitrary components/HTML/JS,
spring easing, sequencing groups, embedded fonts, remote assets.
