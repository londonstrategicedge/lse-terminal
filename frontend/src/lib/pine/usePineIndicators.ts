// Pine Script on the charts: keeping each script's drawing up to date with the chart's bars.
//
// The chart's wrapper calls usePineIndicators with the indicator settings and the candles it is about to hand
// to the chart, and passes on what comes back. A settings object with no Pine Script indicator comes back as
// it went in, and nothing is fetched or started.
//
// A script is run again when the bars it ran on are no longer the chart's (a new bar, older history loaded,
// another symbol or timeframe), and at most every few seconds while only the last bar is moving.
import { useEffect, useMemo, useRef, useState } from 'react';
import { timeframeToMinutes } from '@/components/chart/hooks/useCandleFetch';
import { PINE_OPEN, pineHash, pineRunner, type PineBars, type PineSymbol, type PineVisuals } from './pineClient';

/** A custom indicator of the chart that is a Pine Script: `expression` holds the script. */
export interface PineIndicator {
    id: string;
    name: string;
    expression: string;
    enabled: boolean;
    display: 'overlay' | 'subplot';
    color: string;
    lineWidth: number;
    zeroLine: boolean;
    kind: 'pine';
}

interface Candle { time: number; open: number; high: number; low: number; close: number; volume?: number }

/** One script's last run, with the bars it was run on. */
export interface PineHeld {
    key: string;
    visuals: PineVisuals | null;
    error: string;
    /** Open times (ms) of the bars the script was run on. */
    times: Float64Array;
    lastClose: number;
    at: number;
    /** The first series laid on the chart's own bars, kept between runs of the chart's indicator memo (pineForChart). */
    _data?: { n: number; first: number; data: number[] };
}

/** While only the last bar moves, a script is run again no sooner than this. */
const MOVING_BAR_MS = 3000;
/** Bars change in bursts (a history page, a symbol switch): wait this long for them to settle. */
const SETTLE_MS = 200;

export function isPine(ci: unknown): ci is PineIndicator {
    return !!ci && typeof ci === 'object' && (ci as { kind?: unknown }).kind === 'pine';
}

/**
 * The width of one bar in ms: the commonest step between the chart's last bars (a weekend or a holiday is a longer
 * step, never the commonest). The Terminal draws bars of whatever width a source gives, the user's own files among
 * them, so the bars themselves are asked; the timeframe's name is the answer only while there are too few bars.
 */
export function pineBarMs(timeframe: string, candles?: Candle[]): number {
    const n = candles ? candles.length : 0;
    if (candles && n >= 3) {
        const counts = new Map<number, number>();
        let best = 0;
        let bestCount = 0;
        for (let i = Math.max(1, n - 300); i < n; i++) {
            const step = candles[i].time - candles[i - 1].time;
            if (!(step > 0)) continue;
            const c = (counts.get(step) || 0) + 1;
            counts.set(step, c);
            if (c > bestCount || (c === bestCount && step < best)) { best = step; bestCount = c; }
        }
        if (best > 0) return best;
    }
    const minutes = timeframeToMinutes(timeframe);
    return minutes > 0 ? Math.round(minutes * 60000) : 0;
}

export function pineBars(candles: Candle[]): PineBars {
    const n = candles.length;
    const bars: PineBars = { t: new Float64Array(n), o: new Float64Array(n), h: new Float64Array(n), l: new Float64Array(n), c: new Float64Array(n), v: new Float64Array(n) };
    for (let i = 0; i < n; i++) {
        const c = candles[i];
        bars.t[i] = c.time; bars.o[i] = c.open; bars.h[i] = c.high; bars.l[i] = c.low; bars.c[i] = c.close; bars.v[i] = c.volume || 0;
    }
    return bars;
}

export function pineSymbol(symbol: string): PineSymbol {
    const ticker = (symbol || 'CHART').replace(/[^A-Za-z0-9._-]/g, '').toUpperCase() || 'CHART';
    return { ticker, tickerid: `LSE:${ticker}`, description: symbol };
}

function barsKey(source: string, symbol: string, barMs: number, candles: Candle[]): string {
    const n = candles.length;
    return `${pineHash(source)}|${symbol}|${barMs}|${n}|${n ? candles[0].time : 0}|${n ? candles[n - 1].time : 0}`;
}

type WithCustom = { customIndicators?: unknown[] } | null | undefined;

/**
 * The settings to hand to the chart: each Pine Script indicator carries its last run (`pineRun`).
 * In a build without Pine Script the Pine Script indicators are left out, so that nothing treats a script as a formula.
 */
export function usePineIndicators<T extends WithCustom>(indicators: T, candles: Candle[], symbol: string, timeframe: string): T {
    const list = indicators?.customIndicators;
    const scripts = useMemo(() => (Array.isArray(list) ? list.filter((ci) => isPine(ci) && ci.enabled) as PineIndicator[] : []), [list]);
    const any = useMemo(() => Array.isArray(list) && list.some(isPine), [list]);
    const [held, setHeld] = useState<Map<string, PineHeld>>(() => new Map());

    const latest = useRef({ candles, symbol, timeframe, scripts, held });
    latest.current = { candles, symbol, timeframe, scripts, held };
    const running = useRef<Set<string>>(new Set());
    const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const alive = useRef(true);
    useEffect(() => { alive.current = true; return () => { alive.current = false; if (timer.current) clearTimeout(timer.current); timer.current = null; }; }, []);

    // One look is pending at a time: a stream of ticks cannot keep pushing it back.
    const look = useRef<() => void>(() => { });
    look.current = () => {
        if (timer.current) return;
        timer.current = setTimeout(() => { timer.current = null; pump.current(); }, SETTLE_MS);
    };

    const pump = useRef<() => void>(() => { });
    pump.current = () => {
        const now = latest.current;
        const barMs = pineBarMs(now.timeframe, now.candles);
        const n = now.candles.length;
        if (!PINE_OPEN || !now.scripts.length || !n) return;
        let bars: PineBars | null = null;
        for (const ci of now.scripts) {
            if (running.current.has(ci.id)) continue;
            const key = barsKey(ci.expression, now.symbol, barMs, now.candles);
            const had = now.held.get(ci.id);
            const lastClose = now.candles[n - 1].close;
            if (had && had.key === key && (had.lastClose === lastClose || Date.now() - had.at < MOVING_BAR_MS)) continue;
            if (!barMs) {
                if (!had || had.key !== key) {
                    const none: PineHeld = { key, visuals: null, error: 'A script needs bars of one width; this chart is on ticks', times: new Float64Array(0), lastClose, at: Date.now() };
                    setHeld((prev) => new Map(prev).set(ci.id, none));
                }
                continue;
            }
            if (!bars) bars = pineBars(now.candles);
            const times = bars.t;
            running.current.add(ci.id);
            pineRunner().run(ci.expression, bars, barMs, pineSymbol(now.symbol)).then((run) => {
                running.current.delete(ci.id);
                if (!alive.current) return;
                if ('error' in run && run.stopped && run.error === 'Stopped') return;
                // told apart by what the answer holds: this project is not compiled with strict null checks, which a test of `ok` needs
                const next: PineHeld = { key, visuals: 'result' in run ? run.result : null, error: 'error' in run ? run.error : '', times, lastClose, at: Date.now() };
                setHeld((prev) => new Map(prev).set(ci.id, next));
                // the bars may have moved on while it ran
                look.current();
            });
        }
    };

    // every change of the bars, the symbol, the timeframe or the scripts: look again once they have settled
    const n = candles.length;
    const lastClose = n ? candles[n - 1].close : 0;
    const firstTime = n ? candles[0].time : 0;
    const lastTime = n ? candles[n - 1].time : 0;
    useEffect(() => {
        if (!PINE_OPEN || !scripts.length) return;
        look.current();
    }, [scripts, symbol, timeframe, n, firstTime, lastTime, lastClose]);

    // a script that left the chart leaves nothing behind
    useEffect(() => {
        setHeld((prev) => {
            let changed = false;
            const next = new Map(prev);
            for (const id of prev.keys()) if (!scripts.some((ci) => ci.id === id)) { next.delete(id); changed = true; }
            return changed ? next : prev;
        });
    }, [scripts]);

    return useMemo(() => {
        if (!any || !indicators || !Array.isArray(list)) return indicators;
        if (!PINE_OPEN) return { ...indicators, customIndicators: list.filter((ci) => !isPine(ci)) } as T;
        // Behind a function: the chart walks every object and array of its cached indicator data when older history
        // is loaded (prependNaNToIndicators in ProChart.tsx), and that walk passes a function through untouched.
        // A script says itself whether it draws over the price or in a pane of its own; once it has run, that is its place.
        return { ...indicators, customIndicators: list.map((ci) => { if (!isPine(ci)) return ci; const run = held.get(ci.id) || null; const display = run && run.visuals ? (run.visuals.overlay ? 'overlay' as const : 'subplot' as const) : ci.display; return { ...ci, display, pineRun: () => run }; }) } as T;
    }, [any, indicators, list, held]);
}

/** Settings as the chart hands them back up (a legend's remove button), without what this file added to them. */
export function withoutPineRuns<T extends WithCustom>(indicators: T): T {
    const list = indicators?.customIndicators;
    if (!indicators || !Array.isArray(list) || !list.some((ci) => isPine(ci) && 'pineRun' in (ci as object))) return indicators;
    return { ...indicators, customIndicators: list.map((ci) => { if (!isPine(ci) || !('pineRun' in (ci as object))) return ci; const { pineRun: _run, ...rest } = ci as PineIndicator & { pineRun?: unknown }; void _run; return rest; }) } as T;
}

function lowerBound(sorted: number[], value: number): number {
    let lo = 0;
    let hi = sorted.length;
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (sorted[mid] < value) lo = mid + 1; else hi = mid;
    }
    return lo;
}

/**
 * A Pine Script indicator as the chart's indicator data holds it: `pineRun` (the script's last run, behind a
 * function, which the renderer reads) and `data`, the script's first series on the chart's own bars, which the
 * chart's legend reads. Called from the chart's indicator memo in place of the formula engine.
 */
export function pineForChart(ci: PineIndicator & { pineRun?: () => PineHeld | null }, timestamps: number[]) {
    const run = ci.pineRun ? ci.pineRun() : null;
    const n = timestamps.length;
    let data: number[];
    const series = run && run.visuals && run.visuals.series.length ? run.visuals.series[0] : null;
    const first = run && run.times.length ? lowerBound(timestamps, run.times[0]) : -1;
    const fits = !!run && first >= 0 && first < n && timestamps[first] === run.times[0];
    if (run && run._data && run._data.n === n && run._data.first === first) {
        data = run._data.data;
    } else {
        data = new Array(n).fill(NaN);
        if (series && fits) {
            const values = series.values;
            const m = Math.min(values.length, n - first);
            for (let k = 0; k < m; k++) data[first + k] = values[k];
        }
        if (run) run._data = { n, first, data };
    }
    return { ...ci, color: series ? series.color : ci.color, data };
}
