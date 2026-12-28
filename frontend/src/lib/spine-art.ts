// Spine artwork cut from a book's own cover, for the cover-colour shelf view.
//
// Every style starts from the same "smart strip": a slice of the cover at the spine's own
// shape (never stretched), chosen for medium detail, away from dense lettering, with a small
// bonus for the cover's left edge (what a wraparound jacket would show). Styles then calm it:
//   soft     sharp head, the rest softly blurred and knocked back toward its mean colour
//   tritone  recoloured into three of the cover's own tones (lifted shadow, vivid, light)
//   mix      tritone for busy, lettering-heavy or grey covers; soft for the rest
//   blend    each spine its own mix of soft and tritone, set by how busy its strip is
// A veil is added under the title only where the art would make it hard to read (4.5:1),
// and the ink is chosen light or dark from the pixels actually under it.
//
// Finished spines are kept in IndexedDB, keyed by the cover URL (which changes when the
// cover does), so a reload or a revisit shows them without drawing again. Drawing stays
// on the page, from an <img>: the browser shrinks an <img> while decoding it, which an
// ImageBitmap in a worker can't reproduce, and the strip choice is sensitive enough that
// a worker picked visibly different slices for some covers.

export type SpineStyle = 'soft' | 'tritone' | 'mix' | 'blend';

export interface SpineArt {
	/** The artwork as an image URL (object URL), sized to the spine. */
	src: string;
	/** Title and author ink. */
	ink: string;
	/** Soft glow behind the lettering, in the veil tone. */
	halo: string;
	/** A representative colour for the pull-off animation's book. */
	bg: string;
}

type RGB = [number, number, number];
type Bucket = [number, number, number, number];

/** A drawn spine, as kept in the store. */
interface Art {
	blob: Blob;
	ink: string;
	halo: string;
	bg: string;
}
interface Stored extends Art {
	at: number;
}

/** Bump when the drawing changes, so stored spines are redrawn. */
const VERSION = 1;

const memo = new Map<string, Promise<SpineArt | null>>();
const images = new Map<string, Promise<HTMLImageElement | null>>();

// A few covers at a time, so a full shelf doesn't fire hundreds of requests at once.
let running = 0;
const waiting: (() => void)[] = [];
async function slot<T>(job: () => Promise<T>): Promise<T> {
	if (running >= 6) await new Promise<void>((r) => waiting.push(r));
	running++;
	try {
		return await job();
	} finally {
		running--;
		waiting.shift()?.();
	}
}

function loadImage(url: string): Promise<HTMLImageElement | null> {
	let p = images.get(url);
	if (!p) {
		p = slot(
			() =>
				new Promise<HTMLImageElement | null>((resolve) => {
					const img = new Image();
					img.decoding = 'async';
					img.onload = () => resolve(img);
					img.onerror = () => resolve(null);
					img.src = url;
				})
		);
		images.set(url, p);
	}
	return p;
}

export function spineArt(coverUrl: string, style: SpineStyle, w: number, h: number): Promise<SpineArt | null> {
	const dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
	// Spine art wants more detail than the shelf thumbnail has.
	const url = coverUrl.replace(/\/sm(?=\?|$)/, '/md');
	const key = `v${VERSION}|${url}|${style}|${w}x${h}@${dpr}`;
	let p = memo.get(key);
	if (!p) {
		p = fromStore(key)
			.then(async (hit) => {
				if (hit) return hit;
				const img = await loadImage(url);
				if (!img) return null;
				const art = await render(img, style, w, h, dpr);
				if (art) save(key, art);
				return art;
			})
			.then((art) => art && { src: URL.createObjectURL(art.blob), ink: art.ink, halo: art.halo, bg: art.bg })
			.catch(() => null);
		memo.set(key, p);
	}
	return p;
}

// ---- the store ----
const DB = 'cwa-spine-art';
const STORE = 'art';
/** Spines kept; past this the oldest go. A spine is a few KB. */
const KEEP = 4000;
let dbp: Promise<IDBDatabase | null> | undefined;

function db(): Promise<IDBDatabase | null> {
	dbp ??= new Promise((resolve) => {
		try {
			const req = indexedDB.open(DB, 1);
			req.onupgradeneeded = () => req.result.createObjectStore(STORE).createIndex('at', 'at');
			req.onsuccess = () => resolve(req.result);
			req.onerror = () => resolve(null);
			req.onblocked = () => resolve(null);
		} catch {
			resolve(null); // No IndexedDB (some private modes): memory only.
		}
	});
	return dbp;
}

async function fromStore(key: string): Promise<Art | null> {
	const d = await db();
	if (!d) return null;
	return new Promise((resolve) => {
		try {
			const req = d.transaction(STORE).objectStore(STORE).get(key);
			req.onsuccess = () => resolve((req.result as Stored | undefined) ?? null);
			req.onerror = () => resolve(null);
		} catch {
			resolve(null);
		}
	});
}

let writes = 0;
async function save(key: string, art: Art) {
	const d = await db();
	if (!d) return;
	try {
		const tx = d.transaction(STORE, 'readwrite');
		const store = tx.objectStore(STORE);
		store.put({ ...art, at: Date.now() } satisfies Stored, key);
		// Now and then, drop the oldest past KEEP.
		if (++writes % 50 === 1) {
			const count = store.count();
			count.onsuccess = () => {
				let extra = count.result - KEEP;
				if (extra <= 0) return;
				store.index('at').openCursor().onsuccess = (e) => {
					const cur = (e.target as IDBRequest<IDBCursorWithValue | null>).result;
					if (!cur || extra-- <= 0) return;
					cur.delete();
					cur.continue();
				};
			};
		}
	} catch {
		// Quota or a closed database: the spine still shows, it just isn't kept.
	}
}

// ---- colour helpers ----
const css = (c: RGB | Bucket, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
const lum = (c: RGB | Bucket) => (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255;
const sat = (c: RGB | Bucket) => (Math.max(c[0], c[1], c[2]) - Math.min(c[0], c[1], c[2])) / 255;
const lin = (v: number) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const relL = (c: RGB | Bucket) => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);

function pixels(src: CanvasImageSource, sx: number, sy: number, sw: number, sh: number, w: number, h: number) {
	const c = document.createElement('canvas');
	c.width = w;
	c.height = h;
	const x = c.getContext('2d', { willReadFrequently: true })!;
	x.drawImage(src, sx, sy, sw, sh, 0, 0, w, h);
	return x.getImageData(0, 0, w, h).data;
}

function quant(d: Uint8ClampedArray): Bucket[] {
	const m = new Map<number, Bucket>();
	for (let i = 0; i < d.length; i += 4) {
		const k = ((d[i] >> 5) << 6) | ((d[i + 1] >> 5) << 3) | (d[i + 2] >> 5);
		const b = m.get(k) ?? [0, 0, 0, 0];
		b[0] += d[i];
		b[1] += d[i + 1];
		b[2] += d[i + 2];
		b[3]++;
		m.set(k, b);
	}
	return [...m.values()].map((b) => [b[0] / b[3], b[1] / b[3], b[2] / b[3], b[3]] as Bucket).sort((a, b) => b[3] - a[3]);
}

function average(d: Uint8ClampedArray): RGB {
	let r = 0, g = 0, b = 0;
	const n = d.length / 4;
	for (let i = 0; i < d.length; i += 4) {
		r += d[i];
		g += d[i + 1];
		b += d[i + 2];
	}
	return [r / n, g / n, b / n];
}

// ---- strip choice ----
interface Strip {
	sx: number;
	sw: number;
	mean: RGB;
	dark: RGB;
	light: RGB;
	cover: Bucket[];
	busy: number; // 0..~2: how busy and graphic the strip is
	grey: boolean;
}

function analyse(img: HTMLImageElement, W: number, H: number): Strip {
	const nw = img.naturalWidth, nh = img.naturalHeight;
	const w = 72, h = 108;
	const d = pixels(img, 0, 0, nw, nh, w, h);
	const L = new Float32Array(w * h);
	for (let p = 0; p < w * h; p++) L[p] = 0.2126 * d[p * 4] + 0.7152 * d[p * 4 + 1] + 0.0722 * d[p * 4 + 2];
	const E = new Float32Array(w * h);
	for (let y = 1; y < h - 1; y++)
		for (let x = 1; x < w - 1; x++) {
			const p = y * w + x;
			E[p] = Math.abs(L[p + 1] - L[p - 1]) + Math.abs(L[p + w] - L[p - w]);
		}
	const sorted = Float32Array.from(E).sort();
	const hi = sorted[Math.floor(sorted.length * 0.93)];
	const stripW = Math.max(3, Math.min(w, Math.round(w * (W / H) * (nh / nw))));
	const cands: { x0: number; e: number; t: number; score?: number }[] = [];
	for (let x0 = 0; x0 + stripW <= w; x0++) {
		let e = 0, t = 0;
		for (let y = 2; y < h - 2; y++)
			for (let x = x0; x < x0 + stripW; x++) {
				const p = y * w + x;
				e += E[p];
				if (E[p] > hi) t++;
			}
		const n = stripW * (h - 4);
		cands.push({ x0, e: e / n, t: t / n });
	}
	const es = cands.map((c) => c.e).sort((a, b) => a - b);
	const target = es[Math.floor(es.length * 0.6)];
	const maxE = es[es.length - 1] || 1;
	for (const c of cands)
		c.score = -Math.abs(c.e - target) / maxE - 1.4 * c.t + (c.x0 <= 1 ? 0.06 : 0) + (c.e / maxE > 0.15 ? 0 : -0.3);
	const pick = cands.reduce((a, c) => (c.score! > a.score! ? c : a));
	const sx = (pick.x0 / w) * nw, sw = (stripW / w) * nw;

	const sd = pixels(img, sx, 0, sw, nh, 12, 72);
	const q = quant(sd);
	// Busyness of the strip itself.
	const fw = 16, fh = 96;
	const fd = pixels(img, sx, 0, sw, nh, fw, fh);
	const FL = new Float32Array(fw * fh);
	let s = 0, sl = 0, sl2 = 0;
	for (let p = 0; p < fw * fh; p++) {
		const c: RGB = [fd[p * 4], fd[p * 4 + 1], fd[p * 4 + 2]];
		FL[p] = lum(c);
		s += sat(c);
		sl += FL[p];
		sl2 += FL[p] * FL[p];
	}
	let sharp = 0;
	for (let y = 1; y < fh - 1; y++)
		for (let x = 1; x < fw - 1; x++) {
			const p = y * fw + x;
			if (Math.abs(FL[p + 1] - FL[p - 1]) + Math.abs(FL[p + fw] - FL[p - fw]) > 0.35) sharp++;
		}
	const n = fw * fh, m = sl / n;
	const satMean = s / n;
	const busy = (sharp / n) * 3 + Math.sqrt(Math.max(0, sl2 / n - m * m)) * 1.2 + satMean * 0.6 - (m > 0.6 ? 0.25 : 0);

	return {
		sx,
		sw,
		mean: average(sd),
		dark: (q.find((c) => lum(c) < 0.35) ?? [20, 20, 24]) as RGB,
		light: (q.find((c) => lum(c) > 0.6) ?? [240, 235, 225]) as RGB,
		cover: quant(pixels(img, 0, 0, nw, nh, 24, 36)),
		busy,
		grey: satMean < 0.1
	};
}

// ---- layers ----
function layer(W: number, H: number, dpr: number) {
	const c = document.createElement('canvas');
	c.width = Math.round(W * dpr);
	c.height = Math.round(H * dpr);
	const x = c.getContext('2d', { willReadFrequently: true })!;
	return [c, x] as const;
}

function drawStrip(x: CanvasRenderingContext2D, img: HTMLImageElement, s: Strip, filter = 'none') {
	x.save();
	x.filter = filter;
	x.drawImage(img, s.sx, 0, s.sw, img.naturalHeight, 0, 0, x.canvas.width, x.canvas.height);
	x.restore();
}

function softLayer(img: HTMLImageElement, s: Strip, W: number, H: number, dpr: number) {
	const [c, x] = layer(W, H, dpr);
	drawStrip(x, img, s, `blur(${1.6 * dpr}px) saturate(1.1)`);
	x.fillStyle = css(s.mean, 0.38);
	x.fillRect(0, 0, c.width, c.height);
	// The head stays crisp, fading into the soft body.
	const head = Math.round(Math.min(46, H * 0.18) * dpr);
	const [hc, hx] = layer(W, H, dpr);
	drawStrip(hx, img, s);
	hx.globalCompositeOperation = 'destination-in';
	const g = hx.createLinearGradient(0, 0, 0, head + 10 * dpr);
	g.addColorStop(0, '#000');
	g.addColorStop(head / (head + 10 * dpr), '#000');
	g.addColorStop(1, 'rgba(0,0,0,0)');
	hx.fillStyle = g;
	hx.fillRect(0, 0, hc.width, head + 10 * dpr);
	x.drawImage(hc, 0, 0);
	return c;
}

function tritoneLayer(img: HTMLImageElement, s: Strip, W: number, H: number, dpr: number) {
	const [c, x] = layer(W, H, dpr);
	drawStrip(x, img, s);
	const id = x.getImageData(0, 0, c.width, c.height);
	const D = id.data;
	const cq = s.cover;
	const byVivid = [...cq].sort((p, q) => sat(q) * Math.sqrt(q[3]) - sat(p) * Math.sqrt(p[3]));
	let mid: RGB = [byVivid[0][0], byVivid[0][1], byVivid[0][2]];
	const hiB = cq.filter((c) => lum(c) > 0.7).sort((p, q) => q[3] - p[3])[0];
	const loB = cq.filter((c) => lum(c) < 0.3).sort((p, q) => q[3] - p[3])[0];
	const hi: RGB = hiB ? [hiB[0], hiB[1], hiB[2]] : [245, 238, 226];
	let lo: RGB = loB ? [loB[0], loB[1], loB[2]] : [30, 30, 40];
	lo = lo.map((v, j) => v + (mid[j] - v) * 0.28) as RGB;
	if (lum(lo) < 0.09) lo = lo.map((v) => v + 18) as RGB;
	if (Math.abs(lum(mid) - lum(lo)) < 0.12) mid = mid.map((v, j) => (v + (hi[j] + (mid[j] - hi[j]) * 0.5)) / 2) as RGB;
	for (let i = 0; i < D.length; i += 4) {
		const o: RGB = [D[i], D[i + 1], D[i + 2]];
		const l = Math.min(1, Math.max(0, (lum(o) - 0.05) / 0.9));
		const [a0, c0, a1, c1] = l < 0.55 ? [0, lo, 0.55, mid] : [0.55, mid, 1, hi];
		let k = (l - a0) / (a1 - a0);
		k = k * k * (3 - 2 * k);
		for (let j = 0; j < 3; j++) D[i + j] = (c0[j] + (c1[j] - c0[j]) * k) * 0.78 + o[j] * 0.22;
	}
	x.putImageData(id, 0, 0);
	return { c, lo };
}

async function render(img: HTMLImageElement, style: SpineStyle, W: number, H: number, dpr: number): Promise<Art | null> {
	const s = analyse(img, W, H);
	const [out, x] = layer(W, H, dpr);

	let k = 0; // share of tritone over soft
	if (style === 'tritone') k = 1;
	else if (style === 'mix') k = s.busy > 1.1 || s.grey ? 1 : 0;
	else if (style === 'blend') {
		k = Math.min(0.9, Math.max(0.2, (s.busy - 0.75) / 0.75));
		if (s.grey) k = Math.max(k, 0.75);
	}
	let veilDark: RGB = s.dark;
	if (k < 1) x.drawImage(softLayer(img, s, W, H, dpr), 0, 0);
	if (k > 0) {
		const t = tritoneLayer(img, s, W, H, dpr);
		x.globalAlpha = k;
		x.drawImage(t.c, 0, 0);
		x.globalAlpha = 1;
		veilDark = t.lo;
	}

	// Legibility: look at what sits under the title (the middle of the spine) and pick ink + veil.
	const y0 = Math.round(H * 0.12 * dpr), y1 = Math.round(H * 0.9 * dpr);
	const d = x.getImageData(Math.round(out.width * 0.25), y0, Math.max(1, Math.round(out.width * 0.5)), y1 - y0).data;
	const Ls: number[] = [];
	for (let i = 0; i < d.length; i += 16) Ls.push(relL([d[i], d[i + 1], d[i + 2]]));
	Ls.sort((a, b) => a - b);
	const worstLight = Ls[Math.floor(Ls.length * 0.9)] ?? 0;
	const worstDark = Ls[Math.floor(Ls.length * 0.1)] ?? 1;
	const cWhite = 1.05 / (worstLight + 0.05), cDark = (worstDark + 0.05) / 0.056;
	const light = cWhite >= cDark;
	const veil: RGB = light ? veilDark : [246, 240, 230];
	const vL = relL(veil), worst = light ? worstLight : worstDark;
	let a = 0;
	for (; a < 0.9; a += 0.05) {
		const m = worst * (1 - a) + vL * a;
		if ((light ? 1.05 / (m + 0.05) : (m + 0.05) / 0.056) >= 4.5) break;
	}
	if (a > 0) {
		const g = x.createLinearGradient(0, y0 - 14 * dpr, 0, y1 + 6 * dpr);
		g.addColorStop(0, css(veil, 0));
		g.addColorStop(0.08, css(veil, a));
		g.addColorStop(0.94, css(veil, a));
		g.addColorStop(1, css(veil, 0));
		x.fillStyle = g;
		x.fillRect(0, y0 - 14 * dpr, out.width, y1 - y0 + 20 * dpr);
	}
	// toBlob encodes off the main thread; toDataURL (before) blocked it for a third of the time.
	const blob = await new Promise<Blob | null>((r) => out.toBlob(r, 'image/webp', 0.86));
	if (!blob) return null;
	return {
		blob,
		ink: light ? '#fcf8f0' : '#141210',
		halo: css(veil, 0.6),
		bg: css(s.mean)
	};
}
