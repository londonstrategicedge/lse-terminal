/**
 * legendFit.ts
 *
 * How the legend's first row (Open / High / Low / Close / Vol, drawn on the
 * crosshair canvas) and the two buttons that follow it (the "Hide OHLC"
 * chevron and the session dot, DOM elements placed at the row's end) are kept
 * inside the chart when the plot is narrower than the row. A chart beside the
 * trade ticket in a 1280-wide window has a plot of about 470 px and the row
 * wants about 690: the words ran on over the price axis and the buttons were
 * placed 150 px outside the chart, on the ticket.
 */

/** The chevron (16), the gap (4) and the session dot (20). */
export const LEGEND_CONTROLS_WIDTH = 40;
/** The space between the row's last character and its buttons. */
export const LEGEND_CONTROLS_GAP = 6;

/**
 * The form and the font the row is drawn in so that it ends inside `room`
 * pixels. `widthAt(compact, fontPx)` is the row's width in the long form
 * ("Open: 1.08032") or the compact one ("O:1.08032"), at a font size.
 * The long form at the full size wherever it fits (nothing changes on a wide
 * chart); otherwise the compact form, at the largest size that fits, never
 * smaller than `minFontPx`.
 */
export function fitLegendRow(
  widthAt: (compact: boolean, fontPx: number) => number,
  room: number,
  fontPx: number,
  minFontPx: number,
): { compact: boolean; fontPx: number } {
  if (widthAt(false, fontPx) <= room) return { compact: false, fontPx };
  for (let px = fontPx; px > minFontPx; px--) {
    if (widthAt(true, px) <= room) return { compact: true, fontPx: px };
  }
  return { compact: true, fontPx: minFontPx };
}

/**
 * Where the row's buttons start, from the chart's left edge: after the row,
 * and never so far right that they leave the chart.
 */
export function legendControlsLeft(rowEnd: number, chartWidth: number): number {
  return Math.max(LEGEND_CONTROLS_GAP, Math.min(rowEnd + LEGEND_CONTROLS_GAP, chartWidth - LEGEND_CONTROLS_WIDTH));
}
