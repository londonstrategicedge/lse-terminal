/**
 * ohlcBarRenderer.ts
 *
 * OHLC bars, the shell's chart type "Bars": a stem from the high to the low, a
 * tick to the left at the open and a tick to the right at the close, in the
 * colour of the bar's direction. No body is filled, which is what tells a bar
 * from a candle. A pure function over a canvas context, like the other
 * renderers here, so it can be drawn onto a recording context in a test.
 */

import type { Candle } from '../core/types';

export interface OhlcBarContext {
  ctx: CanvasRenderingContext2D;
  /** The candles on screen, oldest first. */
  candles: Candle[];
  /** The index of the first of them in the whole series. */
  startIndex: number;
  indexToX: (index: number, startIndex: number) => number;
  priceToY: (price: number) => number;
  /** The chart's candle width at this zoom, in pixels. */
  candleWidth: number;
  colors: { bullish: string; bearish: string };
}

/**
 * The measures of a bar at a zoom: its ticks reach as far from the stem as a
 * candle's body does at that width, and its lines thicken from 1 px to 3 px.
 */
export function ohlcBarMeasures(candleWidth: number): { tick: number; line: number } {
  return {
    tick: Math.max(candleWidth * 0.7, 3) / 2,
    line: Math.max(1, Math.min(3, Math.round(candleWidth * 0.15))),
  };
}

export function renderOhlcBars(c: OhlcBarContext): void {
  const { ctx, candles, startIndex, indexToX, priceToY, candleWidth, colors } = c;
  const { tick, line } = ohlcBarMeasures(candleWidth);
  // A line of odd width is sharp on a pixel's middle, one of even width on its edge.
  const sharp = (v: number) => Math.round(v) + (line % 2 ? 0.5 : 0);
  ctx.lineWidth = line;
  ctx.lineCap = 'butt';
  candles.forEach((candle, i) => {
    const x = sharp(indexToX(startIndex + i, startIndex));
    const openY = sharp(priceToY(candle.open));
    const closeY = sharp(priceToY(candle.close));
    ctx.strokeStyle = candle.close >= candle.open ? colors.bullish : colors.bearish;
    ctx.beginPath();
    // the stem, carried half a line past each end so a tick at the high or the low meets it squarely
    ctx.moveTo(x, priceToY(candle.high) - line / 2);
    ctx.lineTo(x, priceToY(candle.low) + line / 2);
    // the open, to the left
    ctx.moveTo(x - tick, openY);
    ctx.lineTo(x, openY);
    // the close, to the right
    ctx.moveTo(x, closeY);
    ctx.lineTo(x + tick, closeY);
    ctx.stroke();
  });
}
