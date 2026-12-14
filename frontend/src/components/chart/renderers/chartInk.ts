// The chart's ink: what a chart writes and rules with, worked out from the background the chart really has.
//
// A chart's background is the user's (Appearance, Background) and need not match the app's theme: a white chart in the
// dark app, a black one in the light app. Until 2026-12-05 the text colour came from the app's theme, so a white chart
// in the dark app wrote its prices white on white, and the legend's rule moved a study's name towards that same white.
// Everything here is pure, so that a node test holds it (tests/test_chart_ink.mjs); mount.tsx, crosshairRenderer.ts,
// pineRenderer.ts and legendLabel.ts use what this returns.

export interface Rgb { r: number; g: number; b: number; a: number }

/** A colour as the chart and the Pine worker write one: #RGB, #RRGGBB, #RRGGBBAA, rgb(), rgba(). Anything else: null. */
export function parseColour(value: unknown): Rgb | null {
  if (typeof value !== 'string') return null;
  const s = value.trim();
  let m = /^#([0-9a-f]{3})$/i.exec(s);
  if (m) {
    const h = m[1];
    return { r: parseInt(h[0] + h[0], 16), g: parseInt(h[1] + h[1], 16), b: parseInt(h[2] + h[2], 16), a: 1 };
  }
  m = /^#([0-9a-f]{6})([0-9a-f]{2})?$/i.exec(s);
  if (m) {
    const h = m[1];
    return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16),
      a: m[2] ? parseInt(m[2], 16) / 255 : 1 };
  }
  m = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(s);
  if (m) {
    const part = (t: string) => Math.max(0, Math.min(255, Number(t)));
    const a = m[4] === undefined ? 1 : Math.max(0, Math.min(1, Number(m[4])));
    const c = { r: part(m[1]), g: part(m[2]), b: part(m[3]), a };
    return isFinite(c.r + c.g + c.b + c.a) ? c : null;
  }
  return null;
}

const linear = (v: number) => { const c = v / 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
const luminance = (c: Rgb) => 0.2126 * linear(c.r) + 0.7152 * linear(c.g) + 0.0722 * linear(c.b);

/** The contrast of two opaque colours as WCAG reckons it: 1 (the same) to 21 (black on white). */
export function contrast(a: Rgb, b: Rgb): number {
  const la = luminance(a), lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** The least contrast at which writing is left in the colour it was given. The chart's default line blue (#2962FF)
 *  stands at 3.3 on the dark chart (#212121) and 5.0 on the light one, and stays. */
export const MIN_CONTRAST = 2.5;

/** The least contrast at which a candle's wick or border counts as seen on the chart's background. Black on the dark
 *  chart (#212121) stands at 1.3 and is not seen; a mid grey on either chart is. */
export const SEEN_CONTRAST = 1.5;

const BLACK: Rgb = { r: 0, g: 0, b: 0, a: 1 };
const WHITE: Rgb = { r: 255, g: 255, b: 255, a: 1 };

const mix = (from: Rgb, to: Rgb, t: number): Rgb =>
  ({ r: from.r + (to.r - from.r) * t, g: from.g + (to.g - from.g) * t, b: from.b + (to.b - from.b) * t, a: 1 });
const hex = (c: Rgb) => '#' + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');

/** A colour as it looks laid over an opaque ground: a see-through colour lets the ground through. */
export function over(colour: Rgb, ground: Rgb): Rgb {
  const base = { ...ground, a: 1 };
  return colour.a < 1 ? mix(base, { ...colour, a: 1 }, colour.a) : colour;
}

const inkOnRgb = (ground: Rgb) => (contrast(BLACK, ground) >= contrast(WHITE, ground) ? '#000000' : '#ffffff');

/** The chart's text colour on a background: black on a light one, white on a dark one, whichever reads better. A
 *  background this cannot read counts as dark, as the chart's other rules take it (depthMapRenderer.ts). */
export function inkOn(background: unknown): string {
  const bg = parseColour(background);
  return bg ? inkOnRgb({ ...bg, a: 1 }) : '#ffffff';
}

export interface InkPair { background: string; color: string; borderColor: string }

/** What a page lays over a chart in the chart's own colours (a hint, a quiet button, a badge, the one solid action).
 *  `bare` stands on a ground of the chart's background in the chart's ink, ruled faintly in that ink, so candles
 *  under it do not cut through its words; `solid` is the ink itself with the background's colour on it. A
 *  background this cannot read is taken as dark, as `inkOn` takes it. */
export function controlsOn(background: unknown): { bare: InkPair; solid: InkPair } {
  const ink = inkOn(background);
  const ground = parseColour(background) ? String(background).trim() : '#000000';
  const faint = ink === '#000000' ? 'rgba(0, 0, 0, 0.35)' : 'rgba(255, 255, 255, 0.35)';
  return { bare: { background: ground, color: ink, borderColor: faint }, solid: { background: ink, color: ground, borderColor: ink } };
}

/** The chart's quiet ink (pane rules, the last-price line, small labels) on a background: the two greys the chart
 *  has always used, `#999999` on a light chart and `#666666` on a dark one, while that grey can be told from the
 *  background. On a grey background of the Appearance palette's own (`#b2b5be`, `#787b86`) the usual grey is the
 *  background's twin: then the other grey, and where neither can be seen, the ink let through to the background. */
export function dimInkOn(background: unknown): string {
  const ink = inkOn(background);
  const [usual, other] = ink === '#000000' ? ['#999999', '#666666'] : ['#666666', '#999999'];
  const parsed = parseColour(background);
  if (!parsed) return usual;
  const bg = { ...parsed, a: 1 };
  for (const grey of [usual, other]) if (contrast(parseColour(grey) as Rgb, bg) >= MIN_CONTRAST) return grey;
  return hex(mix(parseColour(ink) as Rgb, bg, 0.4));
}

/** `own` as it is while it can be read on `ground`; otherwise `own` moved towards `towards` (the chart's text colour)
 *  in fifths until it can, so that a line's name keeps the line's hue where it can. A colour this cannot read is left
 *  as it is; no colour at all is `towards`. */
export function readable(own: unknown, ground: string, towards: string): string {
  if (typeof own !== 'string' || !own.trim()) return towards;
  const c = parseColour(own), bg = parseColour(ground), fg = parseColour(towards);
  if (!c || !bg || !fg) return own;
  const base = { ...bg, a: 1 };
  const seen = over(c, base);
  if (contrast(seen, base) >= MIN_CONTRAST) return own;
  for (let t = 0.2; t < 0.99; t += 0.2) {
    const moved = mix(seen, fg, t);
    if (contrast(moved, base) >= MIN_CONTRAST) return hex(moved);
  }
  return towards;
}

/** The colour a script's writing is drawn in. A script names its colours without knowing the chart: black words on a
 *  label four fifths see-through read on a white chart and not on a black one. Writing that stands on the chart itself
 *  (`fill` empty) or on a fill the chart shows through (more than half see-through) is drawn black or white when it
 *  cannot be read there; on a fill of the script's own (half opaque or more) the pairing is the script's and is left.
 *  `grounds` are what lies under the fill, the nearest first (a table's own colour under a cell's, a box of the
 *  script's that the words stand in), then the chart. */
export function scriptText(text: string, fill: string | null | undefined, background: string | undefined,
  ...grounds: Array<string | null | undefined>): string {
  const t = parseColour(text), bg = parseColour(background);
  if (!t || !bg) return text;
  let ground: Rgb = { ...bg, a: 1 };
  // from the chart upwards: each layer as it looks on what is under it
  const layers = [fill, ...grounds].filter((c) => typeof c === 'string' && c.trim());
  let own = 0;   // how much of what is under the words is the script's own colour
  for (let i = layers.length - 1; i >= 0; i--) {
    const layer = parseColour(layers[i]);
    if (!layer) return text;                     // a colour this cannot read: the pairing is left
    ground = over(layer, ground);
    own = own + (1 - own) * layer.a;
  }
  if (own >= 0.5) return text;
  // The words' own colour is judged as if it were solid: how faint they are is the script's to say (a watermark at a
  // fifth of its strength, words hidden by making them wholly see-through), and the ink that replaces a colour is as
  // faint as the colour was.
  if (contrast({ ...t, a: 1 }, ground) >= MIN_CONTRAST) return text;
  const ink = inkOnRgb(ground);
  if (t.a >= 1) return ink;
  const v = ink === '#000000' ? 0 : 255;
  return `rgba(${v}, ${v}, ${v}, ${Math.round(t.a * 1000) / 1000})`;
}

export interface CandleColours {
  bullish: string; bearish: string;
  bullishBorder: string; bearishBorder: string;
  bullishWick: string; bearishWick: string;
}

const seenOn = (colour: unknown, bg: Rgb): boolean => {
  const c = parseColour(colour);
  return !c || contrast(over(c, bg), bg) >= SEEN_CONTRAST;   // a colour this cannot read is left alone
};

/** A candle on a background its colours were not chosen for. A wick that cannot be told from the background takes
 *  its candle's body colour, or the chart's ink when the body cannot be seen either (a hollow candle). A border is
 *  changed only when the body cannot be seen: then it is the ink, or nothing of the candle would be left. A body
 *  colour is never changed. */
export function candleInks<T extends CandleColours>(c: T, background: string): T {
  const parsed = parseColour(background);
  if (!parsed) return c;
  const bg = { ...parsed, a: 1 };
  const ink = inkOnRgb(bg);
  const side = (body: string, border: string, wick: string) => {
    const bodySeen = seenOn(body, bg);
    return {
      wick: seenOn(wick, bg) ? wick : (bodySeen ? body : ink),
      border: bodySeen || seenOn(border, bg) ? border : ink,
    };
  };
  const up = side(c.bullish, c.bullishBorder, c.bullishWick);
  const down = side(c.bearish, c.bearishBorder, c.bearishWick);
  if (up.wick === c.bullishWick && up.border === c.bullishBorder && down.wick === c.bearishWick && down.border === c.bearishBorder) return c;
  return { ...c, bullishWick: up.wick, bullishBorder: up.border, bearishWick: down.wick, bearishBorder: down.border };
}

export interface InkedColours extends CandleColours {
  background: string; text: string; textDim: string; axisLabel?: string;
}

/** A chart's colours with its ink worked out from its own background: the text colour and the quiet ink always; the
 *  axis labels' colour kept while it can be read; wicks and borders as `candleInks` says. */
export function chartInks<T extends InkedColours>(c: T): T {
  const text = inkOn(c.background);
  const inked = candleInks({ ...c, text, textDim: dimInkOn(c.background) }, c.background);
  return typeof c.axisLabel === 'string' && c.axisLabel
    ? { ...inked, axisLabel: readable(c.axisLabel, c.background, text) }
    : inked;
}
