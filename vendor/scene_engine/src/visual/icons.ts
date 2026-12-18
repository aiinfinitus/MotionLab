/**
 * ASM Scene Engine builtin icon registry — Phase 7A.
 *
 * Every icon is ORIGINAL engine-owned vector geometry authored for this
 * project on a 24×24 stroke grid (see docs/ASSET_PROVENANCE.md). No
 * third-party icon pack (Font Awesome / Material / Lucide / Heroicons /
 * Phosphor / Mira / Canva) is referenced, copied, or approximated.
 *
 * Determinism: stable names, stable viewBox "0 0 24 24", stable path
 * order, integer/decimal coordinates only — no runtime randomness.
 * Rendering uses stroke (currentColor → n.color), round caps/joins,
 * stroke width from theme tokens.icons.strokeWidth.
 */

export interface BuiltinIcon {
  viewBox: string;
  paths: string[];
}

const V = "0 0 24 24";
const CIRCLE = "M12 3 a9 9 0 1 0 0.001 0 Z";

export const BUILTIN_ICONS: Readonly<Record<string, BuiltinIcon>> = {
  check: { viewBox: V, paths: ["M4.5 12.5 L9.5 17.5 L19.5 6.5"] },
  cross: { viewBox: V, paths: ["M6 6 L18 18 M18 6 L6 18"] },
  warning: { viewBox: V, paths: [
    "M12 3.5 L21.5 19.5 L2.5 19.5 Z",
    "M12 9.5 L12 14 M12 16.5 L12 17",
  ] },
  info: { viewBox: V, paths: [CIRCLE, "M12 8 L12 8.5 M12 11 L12 16"] },
  question: { viewBox: V, paths: [
    CIRCLE, "M9.2 9.4 a2.9 2.9 0 1 1 4 2.7 C12.4 12.5 12 13 12 14.2", "M12 17 L12 17.5",
  ] },
  "arrow-right": { viewBox: V, paths: ["M4 12 L18 12 M13 6.5 L18.5 12 L13 17.5"] },
  "arrow-left": { viewBox: V, paths: ["M20 12 L6 12 M11 6.5 L5.5 12 L11 17.5"] },
  "arrow-up": { viewBox: V, paths: ["M12 20 L12 6 M6.5 11 L12 5.5 L17.5 11"] },
  "arrow-down": { viewBox: V, paths: ["M12 4 L12 18 M6.5 13 L12 18.5 L17.5 13"] },
  plus: { viewBox: V, paths: ["M12 5 L12 19 M5 12 L19 12"] },
  minus: { viewBox: V, paths: ["M5 12 L19 12"] },
  heart: { viewBox: V, paths: [
    "M12 19.5 C7 15.5 4 12.4 4 9.2 C4 6.8 5.9 5 8.1 5 C9.7 5 11 5.9 12 7.3 C13 5.9 14.3 5 15.9 5 C18.1 5 20 6.8 20 9.2 C20 12.4 17 15.5 12 19.5 Z",
  ] },
  brain: { viewBox: V, paths: [
    "M9.5 4.5 C7.5 4.5 6 6.2 6 8.2 C4.6 8.8 4 10.2 4.3 11.7 C4.6 13.2 5.7 14 7 14.2 C7 16.3 8.6 18 10.5 18 C11.8 18 12.9 17.3 13.3 16.2 L13.3 6.8 C13.3 5.5 11.7 4.5 9.5 4.5 Z",
    "M16.5 8 C18.4 8 19.5 9.4 19.7 10.8 C19.9 12.4 18.9 13.7 17.5 14.2 C17.4 15.8 16.2 17 14.7 17",
  ] },
  lightbulb: { viewBox: V, paths: [
    "M9.5 18.5 L14.5 18.5 M10.5 21 L13.5 21",
    "M12 3.5 C8.4 3.5 5.7 6.3 5.7 9.8 C5.7 12 6.8 13.6 8.2 15.1 L8.2 16.5 L15.8 16.5 L15.8 15.1 C17.2 13.6 18.3 12 18.3 9.8 C18.3 6.3 15.6 3.5 12 3.5 Z",
  ] },
  book: { viewBox: V, paths: [
    "M5 4.5 L10 4.5 C11.2 4.5 12 5.4 12 6.5 L12 19.5 C12 18.2 11.2 17.5 10 17.5 L5 17.5 Z",
    "M19 4.5 L14 4.5 C12.8 4.5 12 5.4 12 6.5 L12 19.5 C12 18.2 12.8 17.5 14 17.5 L19 17.5 Z",
  ] },
  clock: { viewBox: V, paths: [CIRCLE, "M12 7.5 L12 12 L15.5 14"] },
  calendar: { viewBox: V, paths: [
    "M4.5 6.5 L19.5 6.5 L19.5 19.5 L4.5 19.5 Z",
    "M4.5 10.5 L19.5 10.5 M8.5 3.5 L8.5 7.5 M15.5 3.5 L15.5 7.5",
  ] },
  person: { viewBox: V, paths: [
    "M12 5 a3.2 3.2 0 1 0 0.001 0 Z",
    "M5.5 19.5 C5.5 15.5 8.3 13.5 12 13.5 C15.7 13.5 18.5 15.5 18.5 19.5",
  ] },
  people: { viewBox: V, paths: [
    "M9 6 a2.7 2.7 0 1 0 0.001 0 Z",
    "M3.8 18.5 C3.8 15.2 6 13.3 9 13.3 C12 13.3 14.2 15.2 14.2 18.5",
    "M16.5 6.8 a2.4 2.4 0 1 0 0.001 0 Z",
    "M15.8 13.5 C18.3 13.9 20.2 15.6 20.2 18.5",
  ] },
  shield: { viewBox: V, paths: [
    "M12 3.5 L19.5 6 L19.5 11.5 C19.5 16.5 16.2 19.6 12 20.8 C7.8 19.6 4.5 16.5 4.5 11.5 L4.5 6 Z",
    "M8.8 11.8 L11.2 14.2 L15.5 9.8",
  ] },
  star: { viewBox: V, paths: [
    "M12 3.5 L14.6 8.9 L20.5 9.7 L16.2 13.8 L17.3 19.6 L12 16.8 L6.7 19.6 L7.8 13.8 L3.5 9.7 L9.4 8.9 Z",
  ] },
  target: { viewBox: V, paths: [
    "M12 4 a8 8 0 1 0 0.001 0 Z",
    "M12 8.5 a3.5 3.5 0 1 0 0.001 0 Z",
    "M12 11.6 a0.4 0.4 0 1 0 0.001 0 Z",
  ] },
  chart: { viewBox: V, paths: [
    "M4 4 L4 20 L20 20", "M7.5 16.5 L7.5 12 M12 16.5 L12 8.5 M16.5 16.5 L16.5 5.5",
  ] },
  document: { viewBox: V, paths: [
    "M6 3.5 L14 3.5 L18.5 8 L18.5 20.5 L6 20.5 Z",
    "M14 3.5 L14 8 L18.5 8",
    "M8.5 12.5 L15.5 12.5 M8.5 16 L15.5 16",
  ] },
  search: { viewBox: V, paths: [
    "M10.5 4.5 a6 6 0 1 0 0.001 0 Z",
    "M14.8 14.8 L19.5 19.5",
  ] },
  gear: { viewBox: V, paths: [
    "M12 8.8 a3.2 3.2 0 1 0 0.001 0 Z",
    "M12 3.5 L12 5.5 M12 18.5 L12 20.5 M3.5 12 L5.5 12 M18.5 12 L20.5 12",
    "M6 6 L7.4 7.4 M16.6 16.6 L18 18 M18 6 L16.6 7.4 M7.4 16.6 L6 18",
  ] },
  home: { viewBox: V, paths: [
    "M4 11.5 L12 4.5 L20 11.5 M6.5 10 L6.5 19.5 L17.5 19.5 L17.5 10",
    "M10 19.5 L10 14.5 L14 14.5 L14 19.5",
  ] },
  location: { viewBox: V, paths: [
    "M12 21 C8 16 5.5 12.8 5.5 9.5 a6.5 6.5 0 1 1 13 0 C18.5 12.8 16 16 12 21 Z",
    "M12 7.5 a2 2 0 1 0 0.001 0 Z",
  ] },
  // ── Phase 7C generic educational symbols (original geometry) ──
  wave: { viewBox: V, paths: [
    "M3 11 C5 7.5 7 7.5 9 11 C11 14.5 13 14.5 15 11 C17 7.5 19 7.5 21 11",
    "M3 17 C5 13.5 7 13.5 9 17 C11 20.5 13 20.5 15 17 C17 13.5 19 13.5 21 17",
  ] },
  droplet: { viewBox: V, paths: [
    "M12 3.2 C12 3.2 5.8 10.3 5.8 14.4 a6.2 6.2 0 1 0 12.4 0 C18.2 10.3 12 3.2 12 3.2 Z",
    "M9.3 14.6 a3 3 0 0 0 2.7 2.8",
  ] },
  sun: { viewBox: V, paths: [
    "M12 7 a5 5 0 1 0 0.001 0 Z",
    "M12 2.2 L12 4.2 M12 19.8 L12 21.8 M2.2 12 L4.2 12 M19.8 12 L21.8 12",
    "M5 5 L6.4 6.4 M17.6 17.6 L19 19 M19 5 L17.6 6.4 M6.4 17.6 L5 19",
  ] },
  cloud: { viewBox: V, paths: [
    "M6.5 18.5 C4 18.5 2.5 16.8 2.5 14.7 C2.5 12.8 4.2 11.5 6 11.3 C6.6 8.4 9.1 6.5 12.1 6.5 C15.4 6.5 18 8.8 18.2 11.7 C20 12.1 21.5 13.6 21.5 15.3 C21.5 17.2 19.8 18.5 17.5 18.5 Z",
  ] },
  leaf: { viewBox: V, paths: [
    "M5.5 18.5 C5.5 11 10.5 5.5 19 5.5 C19 13.5 13.5 18.5 5.5 18.5 Z",
    "M5.5 18.5 C9 14 12.5 10.5 16.5 7.5",
  ] },
  bolt: { viewBox: V, paths: [
    "M13.5 2.5 L5.5 13.5 L11 13.5 L9.5 21.5 L18.5 10 L13 10 Z",
  ] },
  lock: { viewBox: V, paths: [
    "M5.5 10.5 L18.5 10.5 L18.5 20.5 L5.5 20.5 Z",
    "M8.5 10.5 L8.5 7.5 a3.5 3.5 0 0 1 7 0 L15.5 10.5",
    "M12 14.5 L12 16.5",
  ] },
  key: { viewBox: V, paths: [
    "M8 14.5 a4 4 0 1 0 0.001 0 Z",
    "M10.9 11.6 L20.5 2 M16.5 4.8 L19 7.3 M13.8 7.5 L16.3 10",
  ] },
  database: { viewBox: V, paths: [
    "M4.5 6 a7.5 3 0 0 0 15 0 a7.5 3 0 0 0 -15 0",
    "M4.5 6 L4.5 18 a7.5 3 0 0 0 15 0 L19.5 6",
    "M4.5 12 a7.5 3 0 0 0 15 0",
  ] },
  network: { viewBox: V, paths: [
    "M7 6 a2.5 2.5 0 1 0 0.001 0 Z",
    "M17 6 a2.5 2.5 0 1 0 0.001 0 Z",
    "M12 17.5 a2.5 2.5 0 1 0 0.001 0 Z",
    "M9.5 6 L14.5 6 M8.8 7.8 L10.8 15.4 M15.2 7.8 L13.2 15.4",
  ] },
  server: { viewBox: V, paths: [
    "M4.5 4 L19.5 4 L19.5 10 L4.5 10 Z",
    "M4.5 14 L19.5 14 L19.5 20 L4.5 20 Z",
    "M7.3 7 L7.3 7.01 M16.7 7 L16.7 7.01 M7.3 17 L7.3 17.01 M16.7 17 L16.7 17.01",
  ] },
  folder: { viewBox: V, paths: [
    "M3.5 6 L9.5 6 L11.8 8.4 L20.5 8.4 L20.5 19 L3.5 19 Z",
    "M3.5 6 L3.5 19",
  ] },
  eye: { viewBox: V, paths: [
    "M2.5 12 C5.5 7 9 5.5 12 5.5 C15 5.5 18.5 7 21.5 12 C18.5 17 15 18.5 12 18.5 C9 18.5 5.5 17 2.5 12 Z",
    "M12 9 a3 3 0 1 0 0.001 0 Z",
  ] },
  flame: { viewBox: V, paths: [
    "M12 21.5 C8 21.5 5.5 18.6 5.5 15 C5.5 10.5 9.5 8 10.5 3.5 C12.5 5.5 13.5 8 13.2 10.3 C14.6 9.7 15.6 8.7 16.1 7.3 C17.8 9.4 18.5 11.7 18.5 14.3 C18.5 18.2 15.6 21.5 12 21.5 Z",
    "M12 17.5 C10.5 17.5 9.7 16.4 9.7 15 C9.7 13.2 11 12.3 12 10.5 C13 12.3 14.3 13.2 14.3 15 C14.3 16.4 13.5 17.5 12 17.5 Z",
  ] },
  snowflake: { viewBox: V, paths: [
    "M12 3.5 L12 20.5 M4.5 7.7 L19.5 16.3 M19.5 7.7 L4.5 16.3",
    "M12 7.5 L9.5 5.5 M12 7.5 L14.5 5.5 M12 16.5 L9.5 18.5 M12 16.5 L14.5 18.5",
    "M5.9 9.9 L6.4 6.6 M5.9 9.9 L3.2 11.1 M18.1 9.9 L20.8 11.1 M18.1 9.9 L17.6 6.6",
    "M18.1 14.1 L17.6 17.4 M18.1 14.1 L20.8 12.9 M5.9 14.1 L3.2 12.9 M5.9 14.1 L6.4 17.4",
  ] },
  molecule: { viewBox: V, paths: [
    "M7 7 a3 3 0 1 0 0.001 0 Z",
    "M17 9 a2.4 2.4 0 1 0 0.001 0 Z",
    "M11 17.5 a2.7 2.7 0 1 0 0.001 0 Z",
    "M9.8 8.4 L14.7 8.7 M8.8 9.7 L10 14.9 M15.6 11.1 L13.1 15.7",
  ] },
};

// Legacy aliases from the Phase 1 placeholder set (kept resolvable so any
// spec/asset written against them never breaks).
const ALIASES: Record<string, string> = {
  circle: "info",
  arrow: "arrow-right",
};

export function builtinIcon(name: string): BuiltinIcon | undefined {
  return BUILTIN_ICONS[name] ?? BUILTIN_ICONS[ALIASES[name] ?? ""] ?? undefined;
}

export function listBuiltinIcons(): string[] {
  return [...Object.keys(BUILTIN_ICONS), ...Object.keys(ALIASES)];
}
