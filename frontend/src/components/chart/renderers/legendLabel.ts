// The chart legend's line for a custom study drawn over the price (an engine indicator, a formula, a Pine Script):
// whether it has one, what it says and in which colour. Pure, so that a node test holds it
// (tests/test_chart_legend_names.mjs); crosshairRenderer.ts writes what this returns.
//
// A Pine Script study always has a line. The legend's clickable row (ProChart.tsx: the selected band, Settings, Remove,
// More options) is made for every applied study, and until 2026-12-04 the name was written only for a study whose first
// plot had a value: a script that draws a table, boxes, labels or lines and plots nothing had the row and the buttons
// with no name in it. Such a study is written by its name alone, in the chart's own text colour (the placeholder
// colour the shell gives every script is not the script's).
//
// A name is written in its plot's colour only while that can be read on the chart's background. A script chooses any
// colour (a navy line on the dark chart, a yellow one on the light chart); below LEGEND_MIN_CONTRAST the colour is
// moved towards the chart's text colour until it can be read, so the name keeps the line's hue where it can.

interface Rgb { r: number; g: number; b: number; a: number }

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

/** The least contrast against the chart's background at which a name is left in its plot's own colour. The chart's
 *  default line blue (#2962FF) stands at 3.3 on the dark chart (#212121) and 5.0 on the light one, and stays. */
export const LEGEND_MIN_CONTRAST = 2.5;

const mix = (from: Rgb, to: Rgb, t: number): Rgb =>
  ({ r: from.r + (to.r - from.r) * t, g: from.g + (to.g - from.g) * t, b: from.b + (to.b - from.b) * t, a: 1 });
const hex = (c: Rgb) => '#' + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');

/** The colour a legend name is written in: `own` as it is while it can be read on `background`, otherwise `own` moved
 *  towards `text` (the chart's text colour) as far as it takes. A colour this cannot read is left as it is. */
export function legendColour(own: unknown, background: string, text: string): string {
  if (typeof own !== 'string' || !own.trim()) return text;
  const c = parseColour(own), bg = parseColour(background), fg = parseColour(text);
  if (!c || !bg || !fg) return own;
  const ground = { ...bg, a: 1 };
  const seen = c.a < 1 ? mix(ground, { ...c, a: 1 }, c.a) : c;   // a see-through colour as it looks on the chart
  if (contrast(seen, ground) >= LEGEND_MIN_CONTRAST) return own;
  for (let t = 0.2; t < 0.99; t += 0.2) {
    const moved = mix(seen, fg, t);
    if (contrast(moved, ground) >= LEGEND_MIN_CONTRAST) return hex(moved);
  }
  return text;
}

export interface LegendEntry { id: string; name?: string; display?: string; kind?: string; color?: string; data?: unknown }
export interface LegendLabel { key: string; text: string; color: string }

// A plot whose every value is NaN draws no line. For an engine indicator or a formula that is all there would be to
// name, and a name with nothing on the chart reads as writing that stayed after the study was closed: no line then.
const hasValue = (data: unknown): data is number[] => {
  if (!Array.isArray(data)) return false;
  for (let i = 0; i < data.length; i++) { const v = data[i]; if (typeof v === 'number' && isFinite(v)) return true; }
  return false;
};

/** The legend's lines for the custom studies drawn over the price, in the chart's own order: `key` is the one the
 *  clickable row reads its width by (`custom_overlay_<id>`), `index` the bar under the crosshair. */
export function customOverlayLabels(entries: readonly LegendEntry[] | null | undefined, index: number,
  formatValue: (v: number) => string, background: string, text: string): LegendLabel[] {
  const out: LegendLabel[] = [];
  for (const ci of entries || []) {
    if (!ci || ci.display !== 'overlay') continue;
    const key = `custom_overlay_${ci.id}`;
    if (hasValue(ci.data)) {
      // An entry's data can lag the live candles by a few bars: the newest value it has, then.
      const at = Math.min(index, ci.data.length - 1);
      out.push({ key, text: `${ci.name}: ${formatValue(ci.data[at] ?? NaN)}`, color: legendColour(ci.color || '#f59e0b', background, text) });
    } else if (ci.kind === 'pine') {
      out.push({ key, text: String(ci.name || 'Pine Script'), color: text });
    }
  }
  return out;
}
