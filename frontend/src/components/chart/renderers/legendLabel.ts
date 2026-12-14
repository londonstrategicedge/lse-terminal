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

// The colour reckoning itself (reading a colour, contrast, the walk towards the text colour) is the chart's one ink
// module, chartInk.ts; the text colour handed in is worked out there from the chart's own background, so a name is
// moved towards black on a white chart and towards white on a black one, whatever the app's theme.
import { parseColour, contrast, MIN_CONTRAST, readable } from './chartInk';

export { parseColour, contrast };

/** The least contrast against the chart's background at which a name is left in its plot's own colour. */
export const LEGEND_MIN_CONTRAST = MIN_CONTRAST;

/** The colour a legend name is written in: `own` as it is while it can be read on `background`, otherwise `own` moved
 *  towards `text` (the chart's text colour) as far as it takes. A colour this cannot read is left as it is. */
export function legendColour(own: unknown, background: string, text: string): string {
  return readable(own, background, text);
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
