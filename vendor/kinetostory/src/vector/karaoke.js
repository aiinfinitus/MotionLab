/** Return caption fragments active at t using the half-open interval [start, end). */
export function activeCaptionFragments(words, time) {
  if (!Array.isArray(words) || !Number.isFinite(time)) {
    throw new TypeError('Caption fragments and a finite time are required.');
  }
  return words.filter((word) => Number.isFinite(word?.start) && Number.isFinite(word?.end)
    && word.end > word.start && time >= word.start && time < word.end);
}
