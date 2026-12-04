// Pine Script on the charts: the page's side.
//
// The engine that runs a script is a separate program (public/pine/, AGPL-3.0-only: its README says what
// it is). Nothing of it is imported here. This file starts it as a worker from its own address, sends it
// a script with the chart's bars, and reads back plain data. It ends the worker when a script takes too
// long, which is the only thing that stops a script that never finishes.
//
// In the Terminal the worker's files are lse_terminal/ui/static/pine/, served beside the page.

/** Whether this build offers Pine Script on the charts. */
export const PINE_OPEN: boolean = true;

/** Changes the worker's address, so that a browser or a cache in front of the site never keeps an old one. */
export const PINE_WORKER_VERSION = '2';

/** How long one script may run on a chart before its worker is ended. */
export const PINE_TIME_LIMIT_MS = 10_000;

/** The longest script the editor takes (TradingView's own request limit is 5 MB; a chart needs far less). */
export const PINE_MAX_SOURCE = 200_000;

export interface PineBars {
    /** Bar open times in milliseconds, oldest first. */
    t: Float64Array;
    o: Float64Array;
    h: Float64Array;
    l: Float64Array;
    c: Float64Array;
    v: Float64Array;
}

export interface PineSymbol {
    ticker: string;
    tickerid?: string;
    description?: string;
    type?: string;
    currency?: string;
    mintick?: number;
    timezone?: string;
}

export interface PineSeries {
    title: string;
    style: 'line' | 'stepline' | 'histogram' | 'columns' | 'circles' | 'cross' | 'area';
    color: string;
    width: number;
    /** One value a bar; NaN where the script drew nothing. */
    values: Float64Array;
    /** A colour for each bar where the script changed it: 0 is `color`, k is `palette[k - 1]`. */
    palette: string[] | null;
    colorIndex: Uint8Array | null;
}

export interface PineRef { kind: 'series' | 'hline'; index: number }

export interface PineMark {
    title: string;
    /** triangle_up, triangle_down, arrow_up, arrow_down, circle, cross, xcross, diamond, square, flag, label_up, label_down, or char */
    glyph: string;
    char: string;
    text: string;
    location: 'above' | 'below' | 'top' | 'bottom' | 'absolute';
    color: string;
    textcolor: string;
    size: string;
    at: Int32Array;
    prices: Float64Array | null;
    palette: string[] | null;
    colorIndex: Uint8Array | null;
    glyphs: string[] | null;
    locations?: string[] | null;
}

export interface PineLabel { x: number; y: number; yloc: 'price' | 'above' | 'below'; text: string; color: string; textcolor: string; style: string; size: string }
export interface PineLine { x1: number; y1: number; x2: number; y2: number; extend: 'none' | 'left' | 'right' | 'both'; color: string; width: number; dash: 'solid' | 'dashed' | 'dotted'; arrow: string }
export interface PineBox { left: number; top: number; right: number; bottom: number; extend: 'none' | 'left' | 'right' | 'both'; border_color: string; border_width: number; dash: 'solid' | 'dashed' | 'dotted'; bgcolor: string; text: string; text_color: string }
export interface PineTableCell { row: number; column: number; text: string; text_color: string; bgcolor: string; size: string; halign: string }
export interface PineTable { position: string; columns: number; rows: number; bgcolor: string; frame_color: string; frame_width: number; border_color: string; border_width: number; cells: PineTableCell[] }

/** What one script drew, as the worker hands it back. Bar positions are indexes into the bars it was given. */
export interface PineVisuals {
    version: number;
    title: string;
    kind: 'indicator' | 'strategy';
    /** True when the script draws over the price; false when it wants a pane of its own. */
    overlay: boolean;
    n: number;
    series: PineSeries[];
    hlines: { title: string; price: number; color: string; dash: 'solid' | 'dashed' | 'dotted'; width: number }[];
    fills: { a: PineRef; b: PineRef; color: string }[];
    backgrounds: { palette: string[]; index: Uint8Array }[];
    marks: PineMark[];
    labels: PineLabel[];
    lines: PineLine[];
    boxes: PineBox[];
    tables: PineTable[];
    /** Kinds of drawing the script made that the chart does not draw, with how many. */
    skipped: Record<string, number>;
    /** A strategy's plots are drawn; its orders are not run on a chart. */
    orders_not_shown?: boolean;
    ms: number;
}

export type PineRun =
    | { ok: true; result: PineVisuals }
    | { ok: false; error: string; stopped?: boolean };

interface Job {
    id: number;
    message: Record<string, unknown>;
    resolve: (r: PineRun) => void;
    limit: number;
}

function workerAddress(): string {
    // beside the page, wherever the engine serves it
    return new URL(`./pine/pine-worker.js?v=${PINE_WORKER_VERSION}`, document.baseURI).toString();
}

/**
 * One worker, one script at a time. A script that passes its time limit has its worker ended and is told so;
 * the scripts waiting behind it run on a new worker.
 */
class PineRunner {
    private worker: Worker | null = null;
    private queue: Job[] = [];
    private current: Job | null = null;
    private timer: ReturnType<typeof setTimeout> | null = null;
    private next = 1;

    run(source: string, bars: PineBars, barMs: number, symbol: PineSymbol, limit = PINE_TIME_LIMIT_MS): Promise<PineRun> {
        if (source.length > PINE_MAX_SOURCE) {
            return Promise.resolve({ ok: false, error: `The script is longer than ${PINE_MAX_SOURCE.toLocaleString('en-GB')} characters` });
        }
        if (!bars.t.length) return Promise.resolve({ ok: false, error: 'The chart has no bars yet' });
        return new Promise((resolve) => {
            const id = this.next++;
            // copies: the page keeps its own arrays, the worker gets its own
            this.queue.push({ id, resolve, limit, message: { id, op: 'run', source, barMs, symbol, t: bars.t.slice(), o: bars.o.slice(), h: bars.h.slice(), l: bars.l.slice(), c: bars.c.slice(), v: bars.v.slice() } });
            this.pump();
        });
    }

    /** Ends whatever is running and forgets what waits (the chart went away). */
    stop() {
        const waiting = this.queue.splice(0);
        if (this.current) waiting.unshift(this.current);
        this.end();
        for (const job of waiting) job.resolve({ ok: false, error: 'Stopped', stopped: true });
    }

    private end() {
        if (this.timer) clearTimeout(this.timer);
        this.timer = null;
        this.current = null;
        if (this.worker) {
            this.worker.onmessage = null;
            this.worker.onerror = null;
            this.worker.terminate();
            this.worker = null;
        }
    }

    private start(): Worker {
        const worker = new Worker(workerAddress(), { name: 'lse-pine' });
        worker.onmessage = (ev: MessageEvent) => {
            const data = ev.data || {};
            const job = this.current;
            if (!job || data.id !== job.id) return;
            if (this.timer) clearTimeout(this.timer);
            this.timer = null;
            this.current = null;
            job.resolve(data.ok ? { ok: true, result: data.result as PineVisuals } : { ok: false, error: String(data.error || 'The script failed') });
            this.pump();
        };
        worker.onerror = (ev: ErrorEvent) => {
            // the worker itself fell over (it could not be fetched, or the script ran it out of memory)
            const job = this.current;
            ev.preventDefault?.();
            this.end();
            if (job) job.resolve({ ok: false, error: 'The script could not be run: ' + (ev.message || 'the worker stopped') });
            this.pump();
        };
        return worker;
    }

    private pump() {
        if (this.current || !this.queue.length) return;
        const job = this.queue.shift()!;
        this.current = job;
        try {
            if (!this.worker) this.worker = this.start();
            const m = job.message as { t: Float64Array; o: Float64Array; h: Float64Array; l: Float64Array; c: Float64Array; v: Float64Array };
            this.worker.postMessage(job.message, [m.t.buffer, m.o.buffer, m.h.buffer, m.l.buffer, m.c.buffer, m.v.buffer]);
        } catch (e) {
            this.end();
            job.resolve({ ok: false, error: 'The script could not be run: ' + (e instanceof Error ? e.message : String(e)) });
            this.pump();
            return;
        }
        this.timer = setTimeout(() => {
            if (this.current !== job) return;
            this.end();
            job.resolve({ ok: false, stopped: true, error: `Stopped: the script ran for more than ${Math.round(job.limit / 1000)} seconds on this chart` });
            this.pump();
        }, job.limit);
    }
}

let shared: PineRunner | null = null;

/** The page's one runner; the worker and the engine are fetched at the first script. */
export function pineRunner(): PineRunner {
    if (!shared) shared = new PineRunner();
    return shared;
}

/** A short fingerprint of a script, for telling one from another. */
export function pineHash(source: string): string {
    let h1 = 0x811c9dc5;
    let h2 = 0x01000193;
    for (let i = 0; i < source.length; i++) {
        const c = source.charCodeAt(i);
        h1 = Math.imul(h1 ^ c, 0x01000193);
        h2 = Math.imul(h2 + c, 0x85ebca6b) ^ (h2 >>> 13);
    }
    return (h1 >>> 0).toString(36) + (h2 >>> 0).toString(36) + source.length.toString(36);
}

/** Whether a text reads as Pine Script and not as one of the chart's own formulas. */
export function looksLikePine(text: string): boolean {
    return /^\s*\/\/\s*@version\s*=\s*\d+/m.test(text) || /^\s*(indicator|strategy|study)\s*\(/m.test(text);
}
