import { validarStoryboard } from '../../data-sources/validator.js';

import { activeCaptionFragments } from './karaoke.js';

export const VECTOR_FORMATS = Object.freeze({
  '9:16': Object.freeze({ width: 720, height: 1280 }),
  '16:9': Object.freeze({ width: 1280, height: 720 }),
});

export const VECTOR_COLORS = Object.freeze({
  background: '#0b1020',
  panel: '#151e33',
  accent: '#62e8c4',
  second: '#84a7ff',
  muted: '#b7c3d8',
  white: '#ffffff',
  transparent: 'none',
});

/** Return the fraction of the common chart track occupied by a value. */
export function normalizedBarRatio(value, maximum) {
  if (!Number.isFinite(value) || value < 0 || !Number.isFinite(maximum) || maximum < 0) {
    fail('INVALID_VECTOR_BAR', 'A escala da barra exige valores finitos e não negativos.');
  }
  return maximum === 0 ? 0 : value / maximum;
}

const EASES = new Set(['none', 'power1.out', 'power2.out', 'power2.inOut']);
const TEXT_SOURCES = new Set(['texto_kicker', 'texto_titulo', 'texto_subtitulo', 'naracao']);
const ELEMENT_KINDS = new Set(['text', 'metric', 'bar', 'caption', 'rect', 'circle', 'line', 'path', 'group']);
const MAX_DEPTH = 3;

export class VectorSceneError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'VectorSceneError';
    this.code = code;
  }
}

function fail(code, message) {
  throw new VectorSceneError(code, message);
}

function record(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function bounded(value, minimum, maximum) {
  return typeof value === 'number' && Number.isFinite(value) && value >= minimum && value <= maximum;
}

function validatePathData(path) {
  if (typeof path !== 'string' || path.length > 256) fail('INVALID_VECTOR_PATH', 'O path vetorial excede o limite permitido.');
  const tokens = path.match(/[MLCQZmlcqz]|(?:\d+(?:\.\d+)?|\.\d+)/gu) ?? [];
  if (tokens.join('').replace(/\s/gu, '') !== path.replace(/[\s,]/gu, '')) {
    fail('INVALID_VECTOR_PATH', 'O path aceita somente comandos M, L, C, Q e Z com coordenadas normalizadas.');
  }
  let index = 0;
  let commands = 0;
  const arity = { M: 2, L: 2, C: 6, Q: 4, Z: 0 };
  while (index < tokens.length) {
    const command = tokens[index];
    if (!/^[MLCQZmlcqz]$/u.test(command)) fail('INVALID_VECTOR_PATH', 'O path contém coordenadas sem comando explícito.');
    index += 1;
    const count = arity[command.toUpperCase()];
    for (let coordinate = 0; coordinate < count; coordinate += 1) {
      const token = tokens[index];
      if (token === undefined || /^[MLCQZmlcqz]$/u.test(token)) fail('INVALID_VECTOR_PATH', 'O path contém um comando incompleto.');
      const number = Number(token);
      if (!bounded(number, 0, 1)) fail('INVALID_VECTOR_PATH', 'As coordenadas do path precisam estar no intervalo normalizado 0..1.');
      index += 1;
    }
    commands += 1;
    if (commands > 24) fail('INVALID_VECTOR_PATH', 'O path contém comandos demais.');
  }
  if (commands === 0 || !/^M/iu.test(tokens[0])) fail('INVALID_VECTOR_PATH', 'O path precisa começar com M.');
  return tokens;
}

const ELEMENT_KEYS = new Set([
  'id', 'kind', 'layer', 'source', 'target', 'graph_index', 'x', 'y', 'width', 'height', 'radius',
  'font_factor', 'max_lines', 'align', 'color', 'opacity', 'rotation', 'path', 'children', 'motion',
]);
const MOTION_KEYS = new Set(['delay_frames', 'duration_frames', 'ease', 'from']);
const MOTION_FROM_KEYS = new Set(['opacity', 'y', 'scale', 'rotation']);

function validateMotion(motion) {
  if (!record(motion) || Object.keys(motion).some((key) => !MOTION_KEYS.has(key))) {
    fail('INVALID_VECTOR_MOTION', 'A animação contém propriedades não permitidas.');
  }
  if (!Number.isInteger(motion.delay_frames) || motion.delay_frames < 0 || motion.delay_frames > 100
    || !Number.isInteger(motion.duration_frames) || motion.duration_frames < 1 || motion.duration_frames > 100
    || !EASES.has(motion.ease)) {
    fail('INVALID_VECTOR_MOTION', 'A animação precisa usar quadros limitados e easing permitido.');
  }
  if (motion.from !== undefined) {
    if (!record(motion.from) || Object.keys(motion.from).some((key) => !MOTION_FROM_KEYS.has(key))) {
      fail('INVALID_VECTOR_MOTION', 'O estado inicial da animação contém propriedades não permitidas.');
    }
    const ranges = { opacity: [0, 1], y: [-0.15, 0.15], scale: [0.05, 1.5], rotation: [-15, 15] };
    for (const [key, value] of Object.entries(motion.from)) {
      if (!bounded(value, ...ranges[key])) fail('INVALID_VECTOR_MOTION', 'O estado inicial ' + key + ' da animação está fora do limite.');
    }
  }
}

function validateElement(element, ids, depth = 0) {
  if (!record(element) || Object.keys(element).some((key) => !ELEMENT_KEYS.has(key))) {
    fail('INVALID_VECTOR_ELEMENT', 'O elemento contém propriedades não declaradas.');
  }
  if (!/^[A-Za-z][A-Za-z0-9_-]{0,47}$/u.test(element.id ?? '') || ids.has(element.id)) {
    fail('INVALID_VECTOR_ELEMENT', 'Cada elemento precisa de id local estável e exclusivo.');
  }
  ids.add(element.id);
  if (!ELEMENT_KINDS.has(element.kind) || !Number.isInteger(element.layer) || element.layer < 0 || element.layer > 20) {
    fail('INVALID_VECTOR_ELEMENT', 'O tipo ou a camada do elemento não é suportado.');
  }
  if ((element.source !== undefined && !['text', 'caption'].includes(element.kind))
    || (element.target !== undefined && element.kind !== 'metric')
    || (element.graph_index !== undefined && element.kind !== 'bar')
    || (element.path !== undefined && element.kind !== 'path')
    || (element.children !== undefined && element.kind !== 'group')) {
    fail('INVALID_VECTOR_ELEMENT', 'O elemento contém uma propriedade incompatível com seu tipo.');
  }
  validateMotion(element.motion);
  if (element.color !== undefined && !Object.hasOwn(VECTOR_COLORS, element.color)) {
    fail('INVALID_VECTOR_STYLE', 'A cor do elemento precisa usar a paleta local allowlist.');
  }
  if (element.opacity !== undefined && !bounded(element.opacity, 0, 1)) fail('INVALID_VECTOR_STYLE', 'A opacidade precisa ficar entre 0 e 1.');
  if (element.rotation !== undefined && !bounded(element.rotation, -15, 15)) fail('INVALID_VECTOR_STYLE', 'A rotação excede o limite permitido.');
  for (const key of ['x', 'y']) {
    if (element[key] !== undefined && !bounded(element[key], 0, 1)) fail('INVALID_VECTOR_GEOMETRY', key + ' deve estar normalizado entre 0 e 1.');
  }
  for (const key of ['width', 'height']) {
    if (element[key] !== undefined && !bounded(element[key], Number.MIN_VALUE, 1)) fail('INVALID_VECTOR_GEOMETRY', key + ' deve estar no intervalo (0, 1].');
  }
  if (element.radius !== undefined && !bounded(element.radius, Number.MIN_VALUE, 0.5)) fail('INVALID_VECTOR_GEOMETRY', 'O raio precisa estar no intervalo (0, 0.5].');
  if (element.font_factor !== undefined && !bounded(element.font_factor, Number.MIN_VALUE, 0.2)) fail('INVALID_VECTOR_STYLE', 'O tamanho relativo da fonte excede o limite.');
  if (element.max_lines !== undefined && (!Number.isInteger(element.max_lines) || element.max_lines < 1 || element.max_lines > 4)) {
    fail('INVALID_VECTOR_STYLE', 'O texto excede o limite de linhas suportado.');
  }
  if (element.align !== undefined && !['start', 'middle', 'end'].includes(element.align)) fail('INVALID_VECTOR_STYLE', 'Alinhamento textual não suportado.');

  if (element.kind === 'text' && (!TEXT_SOURCES.has(element.source) || !bounded(element.x, 0, 1)
    || !bounded(element.y, 0, 1) || !bounded(element.width, Number.MIN_VALUE, 1)
    || !bounded(element.font_factor, Number.MIN_VALUE, 0.2) || !element.align || !element.color)) {
    fail('INVALID_VECTOR_BINDING', 'Texto precisa vir de um campo textual autorizado do beat.');
  }
  if (element.kind === 'metric' && (element.target !== 'numero_formatado'
    || !bounded(element.x, 0, 1) || !bounded(element.y, 0, 1)
    || !bounded(element.font_factor, Number.MIN_VALUE, 0.2) || !element.color)) {
    fail('INVALID_VECTOR_BINDING', 'Métrica precisa apontar para numero_formatado validado.');
  }
  if (element.kind === 'bar' && (!Number.isInteger(element.graph_index) || element.graph_index < 0 || element.graph_index > 1
    || !bounded(element.x, 0, 1) || !bounded(element.y, 0, 1)
    || !bounded(element.width, Number.MIN_VALUE, 1) || !bounded(element.height, Number.MIN_VALUE, 1) || !element.color)) {
    fail('INVALID_VECTOR_BINDING', 'Barra precisa apontar para uma série gráfica permitida.');
  }
  if (element.kind === 'caption' && (element.source !== 'naracao' || !bounded(element.x, 0, 1)
    || !bounded(element.y, 0, 1) || !bounded(element.width, Number.MIN_VALUE, 1)
    || !bounded(element.font_factor, Number.MIN_VALUE, 0.2) || !Number.isInteger(element.max_lines))) {
    fail('INVALID_VECTOR_BINDING', 'Karaoke precisa derivar da narração original e dos alinhamentos validados.');
  }
  if (element.kind === 'rect' && (!bounded(element.x, 0, 1) || !bounded(element.y, 0, 1)
    || !bounded(element.width, Number.MIN_VALUE, 1) || !bounded(element.height, Number.MIN_VALUE, 1) || !element.color)) {
    fail('INVALID_VECTOR_GEOMETRY', 'Retângulo incompleto ou fora do quadro.');
  }
  if (element.kind === 'circle' && (!bounded(element.x, 0, 1) || !bounded(element.y, 0, 1)
    || !bounded(element.radius, Number.MIN_VALUE, 0.5) || !element.color)) {
    fail('INVALID_VECTOR_GEOMETRY', 'Círculo incompleto ou fora do quadro.');
  }
  if (element.kind === 'line' && (!bounded(element.x, 0, 1) || !bounded(element.y, 0, 1)
    || !bounded(element.width, Number.MIN_VALUE, 1) || !bounded(element.height, 0, 1) || !element.color)) {
    fail('INVALID_VECTOR_GEOMETRY', 'Linha incompleta ou fora do quadro.');
  }
  if (element.kind === 'path') {
    validatePathData(element.path);
    if (!element.color) fail('INVALID_VECTOR_STYLE', 'Path precisa escolher uma cor da paleta.');
  }
  if (element.kind === 'group') {
    if (depth >= MAX_DEPTH || !Array.isArray(element.children) || element.children.length < 1 || element.children.length > 24
      || !bounded(element.x, 0, 1) || !bounded(element.y, 0, 1)
      || !bounded(element.width, Number.MIN_VALUE, 1) || !bounded(element.height, Number.MIN_VALUE, 1)) {
      fail('INVALID_VECTOR_GROUP', 'Grupo vazio, excessivo ou fora do limite de profundidade.');
    }
    for (const child of element.children) validateElement(child, ids, depth + 1);
  }
}

function validateComparableBars(elements, templateName) {
  const bars = [];
  const nestedBars = [];
  function visit(items, nested = false) {
    for (const item of items) {
      if (item.kind === 'bar') (nested ? nestedBars : bars).push(item);
      if (item.kind === 'group') visit(item.children, true);
    }
  }
  visit(elements);
  const allBars = [...bars, ...nestedBars];
  if (templateName === 'grafico' && (allBars.length !== 2 || nestedBars.length)) {
    fail('DISTORTED_VECTOR_SCALE', 'O template comparativo precisa de duas barras diretas no mesmo plano.');
  }
  if (allBars.length < 2) return;
  if (nestedBars.length) fail('DISTORTED_VECTOR_SCALE', 'Barras comparáveis precisam ser elementos diretos, sem escala de grupo.');
  const first = bars[0];
  const geometryAndMotion = (bar) => [bar.x, bar.width, bar.height, bar.layer, bar.motion.delay_frames,
    bar.motion.duration_frames, bar.motion.ease, bar.opacity ?? 1, bar.motion.from?.opacity ?? 0];
  const shared = geometryAndMotion(first);
  const indices = new Set();
  for (const bar of bars) {
    if (geometryAndMotion(bar).some((value, index) => value !== shared[index])) {
      fail('DISTORTED_VECTOR_SCALE', 'Barras comparáveis no template ' + templateName + ' precisam compartilhar origem, largura, altura e timeline.');
    }
    if (indices.has(bar.graph_index) || bar.rotation !== undefined && bar.rotation !== 0
      || bar.opacity !== undefined && bar.opacity !== 1
      || bar.motion.from && Object.keys(bar.motion.from).some((key) => key !== 'opacity')) {
      fail('DISTORTED_VECTOR_SCALE', 'Barras comparáveis não podem ter transformações, opacidade ou estados iniciais individuais.');
    }
    indices.add(bar.graph_index);
  }
  if (bars.some((bar) => bar.x + bar.width > 1 || bar.y + bar.height > 1)) {
    fail('DISTORTED_VECTOR_SCALE', 'Barras comparáveis e seus trilhos precisam permanecer dentro do quadro.');
  }
  for (let left = 0; left < bars.length; left += 1) {
    for (let right = left + 1; right < bars.length; right += 1) {
      if (Math.abs(bars[left].y - bars[right].y) < bars[left].height) {
        fail('DISTORTED_VECTOR_SCALE', 'Linhas de barras comparáveis não podem se sobrepor.');
      }
    }
  }
}

export function validateVectorSceneSpec(spec) {
  if (!record(spec) || Object.keys(spec).some((key) => !['version', 'fps', 'templates'].includes(key))
    || spec.version !== 1 || spec.fps !== 25 || !record(spec.templates)
    || Object.keys(spec.templates).some((key) => !['numero', 'grafico'].includes(key))
    || !Array.isArray(spec.templates.numero) || !Array.isArray(spec.templates.grafico)) {
    fail('INVALID_VECTOR_SCENE', 'A cena precisa usar o contrato vetorial versão 1 a 25 fps.');
  }
  for (const [name, elements] of Object.entries(spec.templates)) {
    if (elements.length < 1 || elements.length > 48) fail('VECTOR_LIMIT', 'O template ' + name + ' excede o limite de elementos.');
    const ids = new Set();
    for (const element of elements) validateElement(element, ids);
    validateComparableBars(elements, name);
  }
  return true;
}

function findFactReference(storyboard, target) {
  const matches = (storyboard.referencias_numericas ?? []).filter((reference) => reference?.alvo === target
    && typeof reference.fact_id === 'string' && typeof reference.indicador_id === 'string');
  const unique = new Map(matches.map((reference) => [reference.fact_id + '\u0000' + reference.indicador_id, reference]));
  if (unique.size !== 1) fail('UNBOUND_VECTOR_METRIC', 'A métrica em ' + target + ' precisa ter referência factual explícita e única.');
  return [...unique.values()][0];
}

function findIndicator(facts, indicatorId) {
  const indicator = facts.indicadores?.find((item) => item?.id === indicatorId);
  if (indicator) return indicator;
  const metadata = facts.metadados ?? {};
  if ((metadata.indicador_id ?? 'principal') === indicatorId) {
    return {
      id: indicatorId,
      unidade: metadata.unidade,
      periodo: metadata.periodo ?? metadata.ano,
      locale: metadata.locale ?? 'pt-BR',
    };
  }
  return null;
}

function factValue(facts, factId, indicatorId) {
  const fact = facts.fatos?.find((item) => String(item?.id) === String(factId));
  if (!fact) return null;
  const value = fact.valores?.[indicatorId] ?? (facts.indicadores?.length ? undefined : fact.value);
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  return { fact, value };
}

function assertMetricBinding(facts, storyboard, target, expectedFactId, expectedValue, expectedIndicatorId = null) {
  const reference = findFactReference(storyboard, target);
  if (expectedFactId && reference.fact_id !== expectedFactId) {
    fail('VECTOR_ENTITY_MISMATCH', target + ' aponta para uma entidade diferente do foco/storyboard.');
  }
  if (expectedIndicatorId && reference.indicador_id !== expectedIndicatorId) {
    fail('VECTOR_INDICATOR_MISMATCH', target + ' aponta para um indicador diferente do gráfico.');
  }
  const indicator = findIndicator(facts, reference.indicador_id);
  const resolved = factValue(facts, reference.fact_id, reference.indicador_id);
  const datasetPeriod = facts.metadados?.periodo ?? facts.metadados?.ano;
  if (!indicator || !indicator.unidade || !indicator.periodo || !resolved || resolved.value !== expectedValue
    || (datasetPeriod && indicator.periodo !== datasetPeriod)) {
    fail('VECTOR_FACT_MISMATCH', target + ' não coincide exatamente com fato finito, indicador e período identificados.');
  }
  return { ...reference, ...resolved, indicator };
}

function supportedUnitSuffix(unit) {
  const canonical = String(unit).trim().toLowerCase();
  if (canonical === '%' || canonical === 'percentual') return '%';
  if (canonical === '‰' || canonical === 'permilagem') return '‰';
  if (canonical === '' || canonical === 'número' || canonical === 'numero') return '';
  fail('UNSUPPORTED_VECTOR_UNIT', 'Unidade "' + unit + '" não tem formatação vetorial verificada.');
}

function formatFactValue(value, indicator) {
  if (!Number.isSafeInteger(value) && Number.isInteger(value)) fail('UNSAFE_VECTOR_NUMBER', 'Inteiro fora da faixa segura para exibição vetorial.');
  const raw = String(value);
  const significant = raw.replace(/[-.]/gu, '').replace(/^0+/u, '');
  if (significant.length > 15 || /e/iu.test(raw)) fail('UNSAFE_VECTOR_NUMBER', 'Precisão do valor não pode ser garantida pela formatação vetorial.');
  const fraction = raw.split('.')[1]?.length ?? 0;
  if (fraction > 6) fail('UNSAFE_VECTOR_NUMBER', 'A formatação vetorial limita a precisão decimal a seis casas.');
  const locale = indicator.locale ?? 'pt-BR';
  if (!['pt-BR', 'en-US'].includes(locale)) fail('UNSUPPORTED_VECTOR_LOCALE', 'Locale vetorial não suportado.');
  const number = new Intl.NumberFormat(locale, {
    minimumFractionDigits: fraction,
    maximumFractionDigits: fraction,
    useGrouping: true,
  }).format(value);
  return number + supportedUnitSuffix(indicator.unidade);
}

function validateCaption(beat, measuredDuration) {
  if (beat.audio?.legenda_modo !== 'karaoke' || !Array.isArray(beat.palavras) || beat.palavras.length < 1) {
    fail('INVALID_KARAOKE_BINDING', 'O beat ' + beat.id + ' precisa dos alinhamentos karaoke verificados.');
  }
  const text = beat.palavras.map((word) => word?.t).join(' ').replace(/\s+/gu, ' ').trim();
  if (text !== String(beat.naracao).replace(/\s+/gu, ' ').trim()) {
    fail('CAPTION_TEXT_MISMATCH', 'Os fragmentos do beat ' + beat.id + ' não preservam a narração original.');
  }
  let previousStart = -1;
  let previousEnd = -1;
  for (const word of beat.palavras) {
    if (typeof word.t !== 'string' || !word.t.trim() || word.t.length > 120
      || !Number.isFinite(word.s) || !Number.isFinite(word.e) || word.s < previousStart
      || word.s < previousEnd - 0.001 || word.e <= word.s || word.e > measuredDuration + 0.04) {
      fail('INVALID_KARAOKE_TIMING', 'Um alinhamento do beat ' + beat.id + ' está incompleto ou fora do áudio medido.');
    }
    previousStart = word.s;
    previousEnd = word.e;
  }
  const result = beat.palavras.map(({ t, s, e }) => ({ text: t, start: s, end: e }));
  if (result.some((word) => activeCaptionFragments(result, word.start).length !== 1)) {
    fail('INVALID_KARAOKE_TIMING', 'Cada instante alinhado deve apontar a um único fragmento da narração.');
  }
  return result;
}

function templateValue(beat, field) {
  const value = beat[field];
  if (typeof value !== 'string' || value.length > 600 || value.includes('\0')) {
    fail('INVALID_VECTOR_TEXT', 'O campo ' + field + ' está ausente ou excede o limite de texto.');
  }
  return value;
}

function compileElement(element, context) {
  const { beat, beatIndex, facts, storyboard, measuredDuration, barMaximum, startFrame } = context;
  const base = {
    id: 'beat-' + String(beat.id) + '-' + element.id,
    kind: element.kind,
    layer: element.layer,
    x: element.x,
    y: element.y,
    width: element.width,
    height: element.height,
    radius: element.radius,
    fontFactor: element.font_factor,
    maxLines: element.max_lines,
    align: element.align,
    color: element.color ? VECTOR_COLORS[element.color] : undefined,
    opacity: element.opacity ?? 1,
    rotation: element.rotation ?? 0,
    motion: {
      startFrame,
      delayFrames: element.motion.delay_frames,
      durationFrames: element.motion.duration_frames,
      ease: element.motion.ease,
      from: element.motion.from ?? {},
    },
  };
  if (element.kind === 'text') return { ...base, text: templateValue(beat, element.source) };
  if (element.kind === 'metric') {
    const numberTarget = 'beats[' + beatIndex + '].numero';
    const number = beat.numero;
    if (typeof number !== 'number' || !Number.isFinite(number)) fail('INVALID_VECTOR_METRIC', 'Beat ' + beat.id + ' não tem métrica numérica finita.');
    const binding = assertMetricBinding(facts, storyboard, numberTarget, String(beat.foco), number);
    const formattedTarget = 'beats[' + beatIndex + '].numero_formatado';
    const formatBinding = findFactReference(storyboard, formattedTarget);
    if (formatBinding.fact_id !== binding.fact_id || formatBinding.indicador_id !== binding.indicador_id) {
      fail('VECTOR_REFERENCE_MISMATCH', 'numero_formatado do beat ' + beat.id + ' referencia fato ou indicador diferente.');
    }
    return { ...base, kind: 'text', text: templateValue(beat, 'numero_formatado'), semantic: 'metric', factId: binding.fact_id, indicatorId: binding.indicador_id };
  }
  if (element.kind === 'bar') {
    const index = element.graph_index;
    const graph = beat.graficos?.[index];
    if (!graph || typeof graph.value !== 'number' || !Number.isFinite(graph.value) || graph.value < 0) {
      fail('INVALID_VECTOR_BAR', 'A barra ' + element.id + ' não está ligada a série do beat ' + beat.id + '.');
    }
    const target = 'beats[' + beatIndex + '].graficos[' + index + '].value';
    const binding = assertMetricBinding(facts, storyboard, target, null, graph.value, graph.serie);
    if (binding.fact.label !== graph.label) fail('VECTOR_ENTITY_MISMATCH', 'O rótulo da barra ' + element.id + ' diverge da entidade referenciada.');
    const graphValues = beat.graficos.map((item) => item?.value);
    if (graphValues.some((value) => typeof value !== 'number' || !Number.isFinite(value) || value < 0)) {
      fail('INVALID_VECTOR_BAR', 'O gráfico possui valores ausentes, negativos ou não finitos.');
    }
    const indicators = beat.graficos.map((item, graphIndex) => assertMetricBinding(
      facts,
      storyboard,
      'beats[' + beatIndex + '].graficos[' + graphIndex + '].value',
      null,
      item.value,
      item.serie,
    ));
    if (indicators.some((other) => other.indicador_id !== binding.indicador_id
      || other.indicator.unidade !== binding.indicator.unidade
      || other.indicator.periodo !== binding.indicator.periodo)) {
      fail('INCOMPARABLE_VECTOR_BAR', 'As barras precisam compartilhar indicador, unidade e período.');
    }
    const maxValue = barMaximum || Math.max(...graphValues);
    return {
      ...base,
      kind: 'bar',
      graphIndex: index,
      label: graph.label,
      valueText: formatFactValue(binding.value, binding.indicator),
      ratio: normalizedBarRatio(binding.value, maxValue),
      factId: binding.fact_id,
      indicatorId: binding.indicador_id,
      period: binding.indicator.periodo,
      unit: binding.indicator.unidade,
    };
  }
  if (element.kind === 'caption') {
    return { ...base, kind: 'caption', words: validateCaption(beat, measuredDuration), beatStartFrame: startFrame };
  }
  if (element.kind === 'path') return { ...base, path: validatePathData(element.path) };
  if (element.kind === 'group') return { ...base, children: element.children.map((child) => compileElement(child, context)) };
  return base;
}

export function compileVectorScene({ facts, storyboard, sceneSpec, format, timeline }) {
  const gate = validarStoryboard(storyboard, facts);
  if (!gate.ok) fail('FACTUAL_GATE_REJECTED', 'O gate factual rejeitou a cena vetorial: ' + gate.problemas.slice(0, 8).join(' '));
  validateVectorSceneSpec(sceneSpec);
  const size = VECTOR_FORMATS[format];
  if (!size) fail('INVALID_VECTOR_FORMAT', 'Formato vetorial deve ser 9:16 ou 16:9.');
  if (!Array.isArray(timeline) || timeline.length !== storyboard.beats.length) {
    fail('INVALID_VECTOR_TIMELINE', 'A timeline medida precisa corresponder a todos os beats.');
  }
  const beats = storyboard.beats.map((beat, index) => {
    if (!['numero', 'grafico'].includes(beat.tipo)) fail('UNSUPPORTED_VECTOR_BEAT', 'Beat ' + beat.id + ' não tem template vetorial verificado.');
    const timing = timeline[index];
    if (!Number.isFinite(timing.videoOffset) || !Number.isFinite(timing.videoDuration)
      || timing.videoOffset < 0 || timing.videoDuration <= 0) fail('INVALID_VECTOR_TIMELINE', 'Tempo do beat ' + beat.id + ' inválido.');
    const template = sceneSpec.templates[beat.tipo];
    if (beat.tipo === 'grafico' && (!Array.isArray(beat.graficos) || beat.graficos.length !== 2)) {
      fail('UNSUPPORTED_VECTOR_CHART', 'O backend vetorial exige exatamente duas séries comparáveis por gráfico.');
    }
    const graphValues = beat.tipo === 'grafico' ? (beat.graficos ?? []).map((item) => item.value) : [];
    const barMaximum = beat.tipo === 'grafico' ? Math.max(...graphValues) : undefined;
    const startFrame = Math.round(timing.videoOffset * sceneSpec.fps);
    const durationFrames = Math.round(timing.videoDuration * sceneSpec.fps);
    const elements = template.map((element) => compileElement(element, {
      beat,
      beatIndex: index,
      facts,
      storyboard,
      measuredDuration: timing.duration,
      barMaximum,
      startFrame,
    }));
    const count = (items) => items.reduce((sum, item) => sum + 1 + (item.children ? count(item.children) : 0), 0);
    if (count(elements) > 64) fail('VECTOR_LIMIT', 'Beat ' + beat.id + ' excedeu o limite de 64 elementos compilados.');
    return { id: beat.id, startFrame, durationFrames, elements };
  });
  const totalFrames = beats.reduce((maximum, beat) => Math.max(maximum, beat.startFrame + beat.durationFrames), 0);
  if (totalFrames < 1 || totalFrames > 60 * sceneSpec.fps) fail('VECTOR_LIMIT', 'Duração vetorial fora do limite de 60 segundos.');
  return { version: 1, format, fps: sceneSpec.fps, ...size, totalFrames, beats };
}
