import {
  ehAno,
  extrairOcorrenciasNumericas,
  normalizarTextoNumerico,
  normalizarTextoSemantico,
  resolverNumero,
  unidadeNoContexto,
} from '../data-sources/numeric.js';
import { createHash } from 'node:crypto';
import { createReadStream } from 'node:fs';
import { FasterWhisperProvider, FASTER_WHISPER_MODEL } from './asr.js';

const MAX_TEXT_CHARS = 2_000;
const MAX_WORDS = 600;
const MAX_WORD_DURATION_SECONDS = 60;
const EDITORIAL_PUNCTUATION = new Set([
  '.', ',', ';', ':', '!', '?', '¿', '¡', '…',
  '"', "'", '“', '”', '‘', '’', '«', '»', '‹', '›',
  '(', ')', '[', ']', '{', '}', '–', '—',
]);
const NUMERIC_BOUNDARY_PUNCTUATION = new Set(
  [...EDITORIAL_PUNCTUATION].filter((character) => character !== '–' && character !== '—'),
);
const SAFE_NFKC_SPACES = new Set(['\u00A0', '\u202F', '\u3000']);
const RAW_ALLOWED_NUMERIC_SYMBOLS = new Set(['%', '‰', '°', 'º', '$', '€', '£', '¥', '₹']);
const MAX_SAFE_BIGINT = BigInt(Number.MAX_SAFE_INTEGER);
const SUPPORTED_ALIGNMENT_UNITS = new Set([
  'percent', 'people', 'deaths', 'cases', 'years', 'count', 'fraction', 'none',
]);

export class AlignmentError extends Error {
  constructor(code, message, details = {}) {
    super(message);
    this.name = 'AlignmentError';
    this.code = code;
    this.details = details;
  }
}

function reject(code, message, details) {
  throw new AlignmentError(code, message, details);
}

function isApprovedDecimalDigit(character) {
  const point = character.codePointAt(0);
  return (point >= 0x30 && point <= 0x39)
    || (point >= 0xff10 && point <= 0xff19)
    || (point >= 0x0660 && point <= 0x0669)
    || (point >= 0x06f0 && point <= 0x06f9);
}

function codePointLabel(character) {
  return `U+${character.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`;
}

function rejectRawSemanticCharacter(side, character, index, reason) {
  reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: o caractere ${codePointLabel(character)} não pode ser normalizado com segurança antes da validação semântica.`, {
    codePoint: codePointLabel(character),
    codePointIndex: index,
    reason,
  });
}

function nextSignificantCharacter(characters, index, direction) {
  for (let cursor = index + direction; cursor >= 0 && cursor < characters.length; cursor += direction) {
    const character = characters[cursor];
    if (/\s/u.test(character) || EDITORIAL_PUNCTUATION.has(character)) continue;
    return character;
  }
  return null;
}

const NUMBER_WORD_START = /^(?:zero|um|uma|dois|duas|tres|três|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|catorze|quatorze|quinze|dezesseis|dezessete|dezoito|dezenove|vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa|cem|cento|duzent[oa]s?|trezent[oa]s?|quatrocent[oa]s?|quinhent[oa]s?|seiscent[oa]s?|setecent[oa]s?|oitocent[oa]s?|novecent[oa]s?|mil|milhao|milhão|milhoes|milhões|virgula|vírgula|ponto)\b/iu;

function nextTokenIsNumberWord(characters, index) {
  const rest = characters.slice(index + 1).join('').trimStart();
  const token = rest.match(/^[\p{L}\p{M}]+/u)?.[0];
  if (!token) return false;
  const canonical = token.normalize('NFD').replace(/\p{M}/gu, '');
  return NUMBER_WORD_START.test(canonical);
}

/**
 * Inspect original text before any parser normalization. Only NFC, decimal
 * digits with an explicit mapping, fullwidth percent, and common Unicode
 * spacing characters may later be compatibility-normalized.
 */
function preflightRawSpeech(text, side) {
  const nfc = text.normalize('NFC');
  if (/[\p{Cc}\p{Cf}\p{Cs}]/u.test(nfc)) {
    reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: caracteres de controle ou formatação são proibidos no texto bruto do alinhamento.`);
  }
  if (/\p{M}/u.test(nfc)) {
    reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: marcas combinantes que não se recompõem em NFC não são suportadas.`);
  }

  const characters = Array.from(nfc);
  for (let index = 0; index < characters.length; index += 1) {
    const character = characters[index];
    const point = character.codePointAt(0);
    const fullwidthDigit = point >= 0xff10 && point <= 0xff19;
    const arabicDigit = (point >= 0x0660 && point <= 0x0669)
      || (point >= 0x06f0 && point <= 0x06f9);
    const approvedCompatibility = fullwidthDigit || character === '％' || SAFE_NFKC_SPACES.has(character);

    if (character.normalize('NFKC') !== character && !approvedCompatibility) {
      rejectRawSemanticCharacter(side, character, index, 'normalização NFKC fora da allowlist');
    }

    if (isApprovedDecimalDigit(character) || /\p{L}/u.test(character) || /\s/u.test(character)) continue;
    if (/\p{Nd}/u.test(character) && !arabicDigit && !fullwidthDigit) {
      rejectRawSemanticCharacter(side, character, index, 'script de dígitos não incluído na allowlist');
    }
    if (EDITORIAL_PUNCTUATION.has(character)) {
      if (character === '–' || character === '—') {
        const next = nextSignificantCharacter(characters, index, 1);
        const previous = nextSignificantCharacter(characters, index, -1);
        if ((next && isApprovedDecimalDigit(next))
          || nextTokenIsNumberWord(characters, index)
          || (!next && previous && isApprovedDecimalDigit(previous))) {
          rejectRawSemanticCharacter(side, character, index, 'travessão próximo de quantidade pode representar sinal ou operador');
        }
      }
      continue;
    }
    if (RAW_ALLOWED_NUMERIC_SYMBOLS.has(character) || character === '％') continue;

    if (character === '-') {
      const previous = characters[index - 1];
      const next = characters[index + 1];
      const attachedLexicalCompound = previous && next
        && /[\p{L}\p{N}]/u.test(previous) && /[\p{L}\p{N}]/u.test(next);
      if (attachedLexicalCompound) continue;
      rejectRawSemanticCharacter(side, character, index, 'hífen isolado ou sinal numérico explícito');
    }

    rejectRawSemanticCharacter(side, character, index, 'símbolo, markup ou pontuação não permitida');
  }
}

function cleanSpeechToken(token) {
  const characters = Array.from(normalizarTextoNumerico(token)
    .normalize('NFC')
    .toLocaleLowerCase('pt-BR'));
  let first = 0;
  let last = characters.length;
  while (first < last && EDITORIAL_PUNCTUATION.has(characters[first])) first += 1;
  while (last > first && EDITORIAL_PUNCTUATION.has(characters[last - 1])) last -= 1;
  return characters.slice(first, last).join('');
}

function significantDigitCount(raw) {
  const significant = String(raw).replace(/\D/gu, '').replace(/^0+/u, '').replace(/0+$/u, '');
  return significant.length || 1;
}

function rejectUnsafePrecision(side, token, reason) {
  reject('UNSAFE_NUMERIC_PRECISION', `${side}: a precisão do número "${token}" não pode ser garantida com segurança.`, {
    token,
    reason,
  });
}

function exactRatioOperand(text, locale, side, ratioToken) {
  const operand = text.trim();
  if (/^[+-]/u.test(operand)) {
    reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: sinais explícitos em razões não são suportados.`, {
      token: ratioToken,
      operand,
    });
  }
  const parsed = extrairOcorrenciasNumericas(`${operand} pessoas`);
  if (parsed.problems.length > 0 || parsed.occurrences.length !== 1) {
    rejectUnsafePrecision(side, ratioToken, 'operando da razão não pôde ser associado a um inteiro exato');
  }
  const occurrence = parsed.occurrences[0];
  if (occurrence.kind === 'digits') {
    const resolved = resolverNumero(occurrence.token, { locale });
    const digits = normalizarTextoNumerico(occurrence.token).replace(/\D/gu, '');
    const exact = BigInt(digits || '0');
    if (!resolved || resolved.decimals !== 0 || !Number.isSafeInteger(resolved.value)
      || exact > MAX_SAFE_BIGINT || BigInt(resolved.value) !== exact) {
      rejectUnsafePrecision(side, ratioToken, 'operando inteiro da razão não é exato ou seguro');
    }
    return exact;
  }
  if (occurrence.kind === 'words' && Number.isSafeInteger(occurrence.value)) {
    return BigInt(occurrence.value);
  }
  rejectUnsafePrecision(side, ratioToken, 'operando por extenso da razão fora do intervalo seguro');
}

function exactRatioKey(occurrence, locale, side) {
  const match = occurrence.token.match(/^(.+?)\s+(?:em|de)\s+cada\s+(.+)$/iu);
  if (!match) rejectUnsafePrecision(side, occurrence.token, 'formato de razão não reconhecido');
  const numerator = exactRatioOperand(match[1], locale, side, occurrence.token);
  const denominator = exactRatioOperand(match[2], locale, side, occurrence.token);
  if (denominator === 0n) rejectUnsafePrecision(side, occurrence.token, 'denominador zero');
  const absNumerator = numerator < 0n ? -numerator : numerator;
  const absDenominator = denominator < 0n ? -denominator : denominator;
  let left = absNumerator;
  let right = absDenominator;
  while (right !== 0n) [left, right] = [right, left % right];
  const divisor = left || 1n;
  const sign = (numerator < 0n) !== (denominator < 0n) ? '-' : '';
  return `${sign}${absNumerator / divisor}/${absDenominator / divisor}`;
}

function validateNumericPrecision(occurrence, resolved, value, side) {
  if (Number.isInteger(value) && !Number.isSafeInteger(value)) {
    rejectUnsafePrecision(side, occurrence.token, 'inteiro fora do intervalo seguro do JavaScript');
  }

  if (occurrence.kind === 'digits') {
    const digits = normalizarTextoNumerico(occurrence.token).replace(/\D/gu, '');
    if (resolved?.decimals === 0) {
      const exactInteger = BigInt(digits || '0');
      if (exactInteger > MAX_SAFE_BIGINT
        || !Number.isInteger(value)
        || BigInt(value) !== exactInteger) {
        rejectUnsafePrecision(side, occurrence.token, 'inteiro convertido sem representação exata');
      }
    } else if (significantDigitCount(digits) > 15) {
      rejectUnsafePrecision(side, occurrence.token, 'mais de 15 algarismos significativos em valor decimal');
    }
    return;
  }

  if (occurrence.kind === 'ratio') return;

  if (significantDigitCount(Math.abs(value)) > 15) {
    rejectUnsafePrecision(side, occurrence.token, 'número por extenso excede 15 algarismos significativos');
  }
}

function rejectUnsupportedNumericBoundary(text, side, token) {
  for (const character of text) {
    if (/\s/u.test(character) || NUMERIC_BOUNDARY_PUNCTUATION.has(character)) continue;
    if (/[\p{L}\p{N}]/u.test(character)) {
      reject('UNSUPPORTED_NUMERIC_CONTEXT', `${side}: caracteres alfanuméricos fora do número não podem ser descartados durante o alinhamento.`, {
        token,
      });
    }
    reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: o símbolo "${character}" não é pontuação editorial permitida nem parte de uma construção numérica suportada.`, {
      token,
      symbol: character,
    });
  }
}

function validateUnconsumedTokenSymbols(original, semanticIndex, semanticTokens, ranges, tokens, side) {
  const normalized = normalizarTextoNumerico(original).normalize('NFC');
  const previousIsNumeric = (direction) => {
    for (let index = semanticIndex + direction; index >= 0 && index < semanticTokens.length; index += direction) {
      if (ranges.some((range) => index >= range.start && index <= range.end)) return true;
      const semanticToken = semanticTokens[index];
      const nearbyOriginal = tokens.slice(semanticToken.tokenStart, semanticToken.tokenEnd + 1)
        .map((word) => word.original).join(' ');
      if (cleanSpeechToken(nearbyOriginal)) return false;
    }
    return false;
  };

  const characters = Array.from(normalized);
  for (let index = 0; index < characters.length; index += 1) {
    const character = characters[index];
    if (/[\p{L}\p{N}]/u.test(character) || EDITORIAL_PUNCTUATION.has(character)) {
      if (character === '–' || character === '—') {
        if (previousIsNumeric(-1) && previousIsNumeric(1)) {
          reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: travessão entre valores não é uma construção numérica suportada.`, {
            token: original,
            symbol: character,
          });
        }
      }
      continue;
    }

    const lexicalHyphen = character === '-'
      && index > 0 && index < characters.length - 1
      && /\p{L}/u.test(characters[index - 1]) && /\p{L}/u.test(characters[index + 1]);
    if (lexicalHyphen) continue;
    reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: o símbolo "${character}" não é pontuação editorial permitida nem parte de uma construção numérica suportada.`, {
      token: original,
      symbol: character,
    });
  }
}

function textTokens(text) {
  const tokens = [];
  for (const match of text.matchAll(/\S+/gu)) {
    const original = match[0];
    const normalized = normalizarTextoSemantico(original);
    tokens.push({
      original,
      normalized,
      key: cleanSpeechToken(original),
      start: match.index,
      end: (match.index ?? 0) + original.length,
    });
  }
  return tokens;
}

function transcribedTokens(words) {
  const tokens = [];
  for (const [index, word] of words.entries()) {
    const text = typeof word?.text === 'string' ? word.text : word?.word;
    if (typeof text !== 'string' || /[\p{Cc}\p{Cf}\p{Cs}]/u.test(text)) {
      reject('INVALID_ASR_WORD', `A palavra reconhecida ${index + 1} está vazia ou contém caracteres de controle.`, { index });
    }
    preflightRawSpeech(text, `ASR word ${index + 1}`);
    if (!text.trim()) reject('INVALID_ASR_WORD', `A palavra reconhecida ${index + 1} está vazia.`, { index });
    if (!Number.isFinite(word.start) || !Number.isFinite(word.end)
      || word.start < 0 || word.end <= word.start || word.end > MAX_WORD_DURATION_SECONDS + 0.1) {
      reject('INVALID_ASR_TIMING', `O intervalo reconhecido ${index + 1} não é finito ou está fora do áudio.`, { index });
    }
    if (!Number.isFinite(word.probability) || word.probability < 0.2 || word.probability > 1) {
      reject('LOW_ASR_CONFIDENCE', `A confiança ASR da palavra ${index + 1} está ausente ou abaixo do limite 0,20.`, {
        index,
        probability: Number.isFinite(word.probability) ? word.probability : null,
      });
    }
    const parts = text.trim().split(/\s+/u);
    for (const part of parts) {
      tokens.push({
        original: part,
        normalized: normalizarTextoSemantico(part),
        key: cleanSpeechToken(part),
        start: word.start,
        end: word.end,
        probability: word.probability,
        rawIndex: index,
      });
      if (tokens.length > MAX_WORDS) reject('TOO_MANY_ASR_WORDS', 'A transcrição excede 600 palavras.');
    }
  }
  return tokens;
}

function rejectUnsupportedUnit(side, occurrence, unit) {
  reject('UNSUPPORTED_NUMERIC_UNIT', `${side}: a unidade numérica "${unit}" não é suportada para alinhamento seguro.`, {
    token: occurrence.token,
    unit,
  });
}

function numericUnit(text, occurrence, side) {
  if (/^[+-]/u.test(occurrence.token)) {
    reject('UNSUPPORTED_NUMERIC_SYMBOL', `${side}: sinais numéricos explícitos não são suportados no alinhamento.`, {
      token: occurrence.token,
    });
  }

  const before = text.slice(Math.max(0, occurrence.start - 16), occurrence.start);
  if (/(?:\br\s*\$|[$€£¥₹])\s*$/u.test(before)) {
    rejectUnsupportedUnit(side, occurrence, 'moeda/símbolo prefixado');
  }

  const after = text.slice(occurrence.end);
  const directUnits = [
    [/^\s*%/u, 'percent'],
    [/^\s*‰/u, 'permille'],
    [/^\s+(?:por\s+cento|porcento|porcentagem|percentual)\b/u, 'percent'],
    [/^\s+(?:por\s+mil|permil)\b/u, 'permille'],
    [/^\s+(?:(?:de|dos?|das?)\s+)?(?:habitantes?|pessoas?)\b/u, 'people'],
    [/^\s+(?:(?:de|dos?|das?)\s+)?(?:obitos?|mortes?)\b/u, 'deaths'],
    [/^\s+(?:(?:de|dos?|das?)\s+)?casos?\b/u, 'cases'],
    [/^\s+(?:(?:de|dos?|das?)\s+)?anos?\b/u, 'years'],
    [/^\s+(?:(?:de|dos?|das?)\s+)?(?:unidades?|contagem)\b/u, 'count'],
  ];
  for (const [pattern, unit] of directUnits) {
    const match = after.match(pattern);
    if (!match) continue;
    if (unit === 'permille') rejectUnsupportedUnit(side, occurrence, unit);
    if (!SUPPORTED_ALIGNMENT_UNITS.has(unit)) rejectUnsupportedUnit(side, occurrence, unit);
    return { unit, sourceEnd: occurrence.end + match[0].length, explicit: true };
  }

  const unsupportedSymbol = after.match(/^\s+(?:[$€£¥₹]|[°º](?:\s*[cf]\b)?)/u);
  if (unsupportedSymbol) rejectUnsupportedUnit(side, occurrence, unsupportedSymbol[0].trim());
  const unsupportedWord = after.match(/^\s+(?:graus?\s+(?:celsius|fahrenheit|kelvin)\b|(?:celsius|fahrenheit|kelvin|graus?|metros?|quilometros?|centimetros?|milimetros?|gramas?|miligramas?|quilogramas?|litros?|mililitros?|reais?|dolares?|euros?|watts?|volts?|decibeis?|decibels?|kg|km|cm|mm|mg|ml|kw|kwh|hz|db)\b)/u);
  if (unsupportedWord) rejectUnsupportedUnit(side, occurrence, unsupportedWord[0].trim());

  // A symbol or letter suffix glued to digits is an explicit, unsupported
  // unit unless it was one of the recognized markers above.
  const compactSuffix = after.match(/^([^\s.,;:!?…)}\]]+)/u)?.[1];
  if (compactSuffix && /[\p{L}\p{S}°º]/u.test(compactSuffix)) {
    rejectUnsupportedUnit(side, occurrence, compactSuffix);
  }

  const contextual = unidadeNoContexto(text, occurrence);
  if (contextual === 'permille') rejectUnsupportedUnit(side, occurrence, contextual);
  if (contextual && !SUPPORTED_ALIGNMENT_UNITS.has(contextual)) rejectUnsupportedUnit(side, occurrence, contextual);
  return { unit: contextual ?? 'none', sourceEnd: occurrence.end, explicit: false };
}

function rejectCompactNumericUnits(tokens, side) {
  for (const token of tokens) {
    const original = normalizarTextoNumerico(token.original);
    const match = original.match(/^([+-]?(?:\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d+)?)(.*)$/u);
    if (!match?.[2]) continue;
    const suffix = match[2].replace(/[.,;:!?…)}\]]+$/u, '');
    if (!suffix || suffix === '%') continue;
    rejectUnsupportedUnit(side, { token: original }, suffix);
  }
}

function sequenceUnits(tokens, { locale, side }) {
  if (tokens.length === 0) return [];
  rejectCompactNumericUnits(tokens, side);
  const semanticTokens = [];
  for (const [tokenIndex, token] of tokens.entries()) {
    const text = token.normalized;
    const previous = semanticTokens.at(-1);
    const decimalContinuation = text.match(/^([,.]\d+(?:[%‰])?)[.,;:!?…]*$/u);
    const percentContinuation = text.match(/^(%|‰)[,;:!?…]*$/u);
    if (previous && /\d$/u.test(previous.text) && decimalContinuation) {
      previous.text += decimalContinuation[1];
      previous.tokenEnd = tokenIndex;
    } else if (previous && /\d(?:[,.]\d+)?$/u.test(previous.text) && percentContinuation) {
      previous.text += percentContinuation[1];
      previous.tokenEnd = tokenIndex;
    } else {
      semanticTokens.push({
        text,
        tokenStart: tokenIndex,
        tokenEnd: tokenIndex,
        lexicalOriginal: token.original,
      });
    }
  }
  const sentence = semanticTokens.map((token) => token.text).join(' ');
  const offsets = [];
  let cursor = 0;
  for (const token of semanticTokens) {
    offsets.push({ start: cursor, end: cursor + token.text.length });
    cursor += token.text.length + 1;
  }

  // The shared numeric parser normalizes accents and can mistake the copula
  // "é" for the numeric conjunction "e" (for example, "é três"). Mask that
  // one lexical token locally while keeping offsets unchanged.
  const parserSentence = semanticTokens.map((token) => (
    cleanSpeechToken(token.lexicalOriginal) === 'é' ? token.text.replace(/^e/iu, 'x') : token.text
  )).join(' ');
  const parsed = extrairOcorrenciasNumericas(parserSentence);
  if (parsed.problems.length > 0) {
    reject('UNSUPPORTED_NUMERIC_FORMAT', `${side}: ${parsed.problems[0]}`, { problems: parsed.problems });
  }

  const ranges = parsed.occurrences.map((occurrence) => {
    const start = offsets.findIndex((offset) => offset.end > occurrence.start);
    let end = offsets.findLastIndex((offset) => offset.start < occurrence.end);
    if (start < 0 || end < start) return null;

    const { unit, sourceEnd, explicit } = numericUnit(sentence, occurrence, side);
    if (sourceEnd > occurrence.end) {
      end = Math.max(end, offsets.findLastIndex((offset) => offset.start < sourceEnd));
    }
    const outsideTokenText = [
      sentence.slice(offsets[start].start, occurrence.start),
      sentence.slice(sourceEnd, offsets[end].end),
    ].join('');
    rejectUnsupportedNumericBoundary(outsideTokenText, side, occurrence.token);
    const resolved = occurrence.kind === 'digits'
      ? resolverNumero(occurrence.token, { locale })
      : null;
    const value = occurrence.kind === 'digits' ? resolved?.value : occurrence.value;
    if (!Number.isFinite(value)) {
      reject('AMBIGUOUS_NUMERIC_FORMAT', `${side}: separador numérico ambíguo ou valor não interpretável: "${occurrence.token}".`, {
        token: occurrence.token,
        index: start,
      });
    }
    validateNumericPrecision(occurrence, resolved, value, side);
    const year = isTemporalYear(sentence, occurrence, value);
    const numericIdentity = occurrence.kind === 'ratio'
      ? `#ratio:${exactRatioKey(occurrence, locale, side)}`
      : `#number:${value}`;
    return {
      start,
      end,
      tokenStart: semanticTokens[start].tokenStart,
      tokenEnd: semanticTokens[end].tokenEnd,
      charStart: occurrence.start,
      charEnd: sourceEnd,
      key: `${numericIdentity}|unit:${unit}|unit_explicit:${explicit}|year:${year}`,
      value,
      unit,
      year,
    };
  }).filter(Boolean);

  for (let index = 1; index < ranges.length; index += 1) {
    if (ranges[index].start <= ranges[index - 1].end) {
      reject('OVERLAPPING_NUMERIC_CLAIMS', `${side}: ocorrências numéricas sobrepostas não podem ser alinhadas com segurança.`);
    }
  }

  const units = [];
  let tokenIndex = 0;
  let rangeIndex = 0;
  while (tokenIndex < semanticTokens.length) {
    const range = ranges[rangeIndex];
    if (range && tokenIndex === range.start) {
      const asrWords = tokens.slice(range.tokenStart, range.tokenEnd + 1);
      units.push({
        key: range.key,
        tokenStart: range.tokenStart,
        tokenEnd: range.tokenEnd,
        start: side === 'asr' ? Math.min(...asrWords.map((word) => word.start)) : null,
        end: side === 'asr' ? Math.max(...asrWords.map((word) => word.end)) : null,
        probabilities: side === 'asr' ? asrWords.map((word) => word.probability) : [],
        numeric: true,
      });
      tokenIndex = range.end + 1;
      rangeIndex += 1;
      continue;
    }
    if (range && tokenIndex > range.start) {
      tokenIndex = range.end + 1;
      rangeIndex += 1;
      continue;
    }

    const token = semanticTokens[tokenIndex];
    const observedTokens = tokens.slice(token.tokenStart, token.tokenEnd + 1);
    const original = observedTokens.map((word) => word.original).join(' ');
    validateUnconsumedTokenSymbols(original, tokenIndex, semanticTokens, ranges, tokens, side);
    const key = cleanSpeechToken(original);
    if (key) {
      units.push({
        key,
        tokenStart: token.tokenStart,
        tokenEnd: token.tokenEnd,
        start: side === 'asr' ? Math.min(...observedTokens.map((word) => word.start)) : null,
        end: side === 'asr' ? Math.max(...observedTokens.map((word) => word.end)) : null,
        probabilities: side === 'asr' ? observedTokens.map((word) => word.probability) : [],
        numeric: false,
      });
    }
    tokenIndex += 1;
  }

  // Keep punctuation and any other non-spoken separators inside adjacent
  // source fragments so the original narration is reconstructible byte for byte.
  if (side === 'source' && units.length > 0) {
    for (let index = 0; index < units.length; index += 1) {
      units[index].tokenStart = index === 0 ? 0 : units[index].tokenStart;
      units[index].tokenEnd = index === units.length - 1
        ? tokens.length - 1
        : units[index + 1].tokenStart - 1;
    }
  }
  return units;
}

function isTemporalYear(text, occurrence, value) {
  if (!Number.isInteger(value) || value < 1800 || value > 2199) return false;
  const before = text.slice(Math.max(0, occurrence.start - 32), occurrence.start);
  const after = text.slice(occurrence.end, Math.min(text.length, occurrence.end + 32));
  if (occurrence.kind === 'digits' && ehAno(text, occurrence)) return true;
  return /\b(?:em|no ano de|ano de|entre|desde|ate|durante)\s*$/u.test(before)
    || /^\s*(?:ano|fiscal|safra)\b/u.test(after);
}

function sourceFragment(source, tokens, first, last) {
  const start = tokens[first].start;
  const end = tokens[last].end;
  return source.slice(start, end);
}

/**
 * Monotonically matches normalized ASR words to the original narration.
 * Numeric values and directly attached percent units are compared semantically;
 * every emitted caption fragment is sliced from the immutable source text.
 */
export function alignPortugueseTranscript({
  sourceText,
  words,
  duration,
  languageConfigured,
  languageDetected,
  languageDetectionIndependent,
  languageProbability,
  locale = 'pt-BR',
}) {
  if (typeof sourceText !== 'string' || sourceText.length > MAX_TEXT_CHARS
    || /[\p{Cc}\p{Cf}\p{Cs}]/u.test(sourceText)) {
    reject('INVALID_SOURCE_TEXT', 'A narração original está vazia, longa ou contém caracteres de controle.');
  }
  preflightRawSpeech(sourceText, 'source');
  if (!sourceText.trim()) reject('INVALID_SOURCE_TEXT', 'A narração original está vazia, longa ou contém caracteres de controle.');
  if (!Number.isFinite(duration) || duration <= 0 || duration > MAX_WORD_DURATION_SECONDS) {
    reject('INVALID_AUDIO_DURATION', 'A duração medida do beat precisa ser finita e estar entre 0 e 60 segundos.');
  }
  if (!Array.isArray(words) || words.length === 0 || words.length > MAX_WORDS) {
    reject('NO_SPEECH', 'A transcrição não contém palavras temporizadas suficientes.');
  }
  const rawAsrText = words.map((word) => (
    typeof word?.text === 'string' ? word.text : typeof word?.word === 'string' ? word.word : ''
  )).join(' ');
  preflightRawSpeech(rawAsrText, 'ASR transcript');
  if (languageConfigured !== 'pt' || languageDetectionIndependent !== true
    || typeof languageDetected !== 'string' || !Number.isFinite(languageProbability)
    || languageProbability < 0 || languageProbability > 1) {
    reject('INVALID_LANGUAGE_EVIDENCE', 'A confirmação do idioma exige detecção automática explícita e probabilidade finita entre 0 e 1.', {
      languageConfigured: languageConfigured ?? null,
      languageDetected: languageDetected ?? null,
      languageDetectionIndependent,
      languageProbability: Number.isFinite(languageProbability) ? languageProbability : null,
    });
  }
  if (languageDetected !== 'pt' || languageProbability < 0.55) {
    reject('WRONG_LANGUAGE', 'A detecção automática não confirmou português com probabilidade mínima de 0,55.', {
      languageConfigured,
      languageDetected,
      languageDetectionIndependent,
      languageProbability,
    });
  }

  const sourceTokens = textTokens(sourceText);
  const asrTokens = transcribedTokens(words);
  if (sourceTokens.length === 0 || asrTokens.length === 0) reject('NO_SPEECH', 'Não há palavras reconhecíveis para alinhar.');

  let previousStart = -Infinity;
  for (const [index, word] of words.entries()) {
    if (word.start < previousStart - 1e-9 || word.end > duration + 0.04) {
      reject('INVALID_ASR_TIMING', `Os tempos ASR do índice ${index} estão fora de ordem ou excedem a duração FFprobe.`, { index });
    }
    previousStart = word.start;
  }

  const sourceUnits = sequenceUnits(sourceTokens, { locale, side: 'source' });
  const asrUnits = sequenceUnits(asrTokens, { locale, side: 'asr' });
  const count = Math.max(sourceUnits.length, asrUnits.length);
  let mismatch = -1;
  for (let index = 0; index < count; index += 1) {
    if (sourceUnits[index]?.key !== asrUnits[index]?.key) {
      mismatch = index;
      break;
    }
  }
  if (mismatch >= 0) {
    reject('TRANSCRIPT_MISMATCH', 'A transcrição diverge da narração aprovada; nenhum texto ASR será publicado como legenda.', {
      index: mismatch,
      expected: sourceUnits[mismatch]?.key ?? null,
      observed: asrUnits[mismatch]?.key ?? null,
      sourceUnits: sourceUnits.length,
      asrUnits: asrUnits.length,
      coverage: count ? (count - 1) / count : 0,
    });
  }

  const fragments = [];
  for (let index = 0; index < sourceUnits.length; index += 1) {
    const sourceUnit = sourceUnits[index];
    const asrUnit = asrUnits[index];
    if (!Number.isFinite(asrUnit.start) || !Number.isFinite(asrUnit.end) || asrUnit.end <= asrUnit.start) {
      reject('INVALID_ASR_TIMING', `O alinhamento da unidade ${index + 1} não tem intervalo medido válido.`, { index });
    }
    const next = {
      t: sourceFragment(sourceText, sourceTokens, sourceUnit.tokenStart, sourceUnit.tokenEnd),
      s: asrUnit.start,
      e: asrUnit.end,
      confidence_asr: Math.min(...asrUnit.probabilities),
    };
    const previous = fragments.at(-1);
    if (previous && next.s < previous.e - 1e-9) {
      previous.e = Math.max(previous.e, next.e);
      previous.t = sourceFragment(sourceText, sourceTokens,
        sourceTokens.findIndex((token) => token.start === previous.__sourceStart),
        sourceUnit.tokenEnd);
      previous.confidence_asr = Math.min(previous.confidence_asr, next.confidence_asr);
    } else if (previous && Math.abs(next.s - previous.s) < 1e-9 && Math.abs(next.e - previous.e) < 1e-9) {
      previous.e = next.e;
      previous.t = `${previous.t} ${next.t}`;
      previous.confidence_asr = Math.min(previous.confidence_asr, next.confidence_asr);
    } else {
      next.__sourceStart = sourceTokens[sourceUnit.tokenStart].start;
      fragments.push(next);
    }
  }

  const published = fragments.map(({ __sourceStart, confidence_asr, ...fragment }) => fragment);
  if (published.map((fragment) => fragment.t).join(' ').replace(/\s+/gu, ' ').trim()
    !== sourceText.replace(/\s+/gu, ' ').trim()) {
    reject('SOURCE_TEXT_NOT_RECONSTRUCTIBLE', 'Os fragmentos alinhados não reconstroem a narração original.');
  }
  if (published.some((fragment) => !Number.isFinite(fragment.s) || !Number.isFinite(fragment.e)
    || fragment.s < 0 || fragment.e <= fragment.s || fragment.e > duration + 0.04)) {
    reject('INVALID_OUTPUT_TIMING', 'O alinhamento final contém intervalos inválidos ou fora do áudio medido.');
  }
  for (let index = 1; index < published.length; index += 1) {
    if (published[index].s < published[index - 1].e - 1e-9) {
      reject('OVERLAPPING_OUTPUT_TIMING', 'O alinhamento final contém fragmentos sobrepostos.');
    }
  }

  const confidence = fragments.map((fragment) => fragment.confidence_asr);
  return {
    fragments: published,
    metrics: {
      language_configured: languageConfigured,
      language_detected: languageDetected,
      language_detection_independent: languageDetectionIndependent,
      language_probability: languageProbability,
      textual_coverage: 1,
      temporal_coverage: published.length / Math.max(1, sourceTokens.length),
      min_word_probability: Math.min(...confidence),
      mean_word_probability: confidence.reduce((sum, value) => sum + value, 0) / confidence.length,
      source_units: sourceUnits.length,
      asr_units: asrUnits.length,
    },
  };
}

async function sha256File(path) {
  const digest = createHash('sha256');
  for await (const chunk of createReadStream(path)) digest.update(chunk);
  return digest.digest('hex');
}

function canonicalJson(value) {
  if (Array.isArray(value)) return value.map(canonicalJson);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonicalJson(value[key])]));
  }
  return value;
}

export function hashAlignmentTimings(fragments) {
  return createHash('sha256').update(JSON.stringify(canonicalJson(fragments)), 'utf8').digest('hex');
}

/** Transcribe each measured WAV locally, then emit only source-text fragments. */
export async function alignAudioBeats({
  beats,
  modelDirectory,
  pythonPath,
  provider = new FasterWhisperProvider({ pythonPath }),
}) {
  const expectedAudioHashes = await Promise.all(beats.map((beat) => sha256File(beat.audioPath)));
  const response = await provider.transcribeBeats({ modelDirectory, beats });
  if (response.model !== FASTER_WHISPER_MODEL.id || response.revision !== FASTER_WHISPER_MODEL.revision
    || response.faster_whisper_version !== FASTER_WHISPER_MODEL.version
    || response.ctranslate2_version !== FASTER_WHISPER_MODEL.ctranslate2
    || response.device !== 'cpu' || response.requested_compute_type !== 'int8'
    || !['int8', 'int8_float32'].includes(response.compute_type)) {
    reject('ASR_RUNTIME_UNVERIFIED', 'A versão/modelo/provider efetivos do ASR não correspondem ao runtime local fixado.');
  }

  const output = [];
  for (const [index, beat] of beats.entries()) {
    const asrBeat = response.beats[index];
    if (String(asrBeat?.id) !== String(beat.id)) {
      reject('ASR_BEAT_MISMATCH', `A bridge ASR retornou uma ordem de beats divergente no índice ${index}.`);
    }
    const aligned = alignPortugueseTranscript({
      sourceText: beat.sourceText,
      words: asrBeat.words,
      duration: beat.duration,
      languageConfigured: asrBeat.language_configured,
      languageDetected: asrBeat.language_detected,
      languageDetectionIndependent: asrBeat.language_detection_independent,
      languageProbability: asrBeat.language_probability,
      locale: 'pt-BR',
    });
    const audioSha256 = await sha256File(beat.audioPath);
    if (audioSha256 !== expectedAudioHashes[index]) {
      reject('AUDIO_CHANGED_DURING_ASR', `O áudio do beat ${index + 1} mudou durante o alinhamento.`);
    }
    const textSha256 = createHash('sha256').update(beat.sourceText, 'utf8').digest('hex');
    const timingsSha256 = hashAlignmentTimings(aligned.fragments);
    const report = {
      beat_id: beat.id,
      model: response.model,
      model_revision: response.revision,
      model_hashes: response.model_hashes,
      faster_whisper_version: response.faster_whisper_version,
      ctranslate2_version: response.ctranslate2_version,
      runtime: {
        device: response.device,
        requested_compute_type: response.requested_compute_type,
        compute_type: response.compute_type,
        cpu_supported_compute_types: response.cpu_supported_compute_types,
        platform: response.platform,
      },
      source_text_sha256: textSha256,
      audio_sha256: audioSha256,
      audio_duration_ffprobe_seconds: beat.duration,
      alignment_timings_sha256: timingsSha256,
      raw_transcript_diagnostic: asrBeat.raw_transcript,
      raw_asr_words: asrBeat.words,
      alignment: aligned.fragments,
      metrics: {
        ...aligned.metrics,
        model_load_seconds: response.timing.model_load_seconds,
        batch_transcription_seconds: response.timing.transcription_seconds,
        peak_rss_bytes: response.timing.peak_rss_bytes,
      },
      method: 'deterministic monotonic token correspondence; no interpolated or redistributed timestamps',
    };
    const reportText = `${JSON.stringify(report, null, 2)}\n`;
    output.push({
      fragments: aligned.fragments.map(({ t, s, e }) => ({ t, s, e })),
      audioSha256,
      textSha256,
      timingsSha256,
      report,
      reportSha256: createHash('sha256').update(reportText, 'utf8').digest('hex'),
      reportText,
    });
  }
  return {
    model: response.model,
    revision: response.revision,
    fasterWhisperVersion: response.faster_whisper_version,
    ctranslate2Version: response.ctranslate2_version,
    device: response.device,
    requestedComputeType: response.requested_compute_type,
    computeType: response.compute_type,
    timing: response.timing,
    beats: output,
  };
}
