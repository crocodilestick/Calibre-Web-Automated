// The book page's backdrop: the cover blurred into a wash of its own colours, fading out
// down the page. It used to be the cover stretched over the whole screen under a live
// `filter: blur(90px)` and a mask, which the GPU redrew on every frame while anything
// moved (the pull-off animation, the wash's own fade-in), at full screen resolution. On a
// large monitor that was the stutter. Here the wash is drawn once, small, into a picture:
// blurred, saturated and faded at 1/16 of the screen's size, then stretched to fill
// it. A wash that soft looks the same stretched, and showing it costs a plain image.

/** Screen pixels per wash pixel. The blur hides the stretch. */
const STEP = 16;
/** The old CSS blur radius, in screen pixels. */
const BLUR = 90;
const SATURATE = 1.3;
/** The old `transform: scale(1.25)`: the cover overfills the screen a little. */
const OVERFILL = 1.25;

const cache = new Map<string, Promise<string | null>>();

/**
 * A data URL of the wash for this cover, sized for the current window, or null when the
 * cover can't be read (the page then shows no wash).
 */
export function coverWash(src: string): Promise<string | null> {
	const w = Math.max(8, Math.round(window.innerWidth / STEP));
	const h = Math.max(8, Math.round(window.innerHeight / STEP));
	const key = `${src}|${w}x${h}`;
	let hit = cache.get(key);
	if (!hit) {
		hit = draw(src, w, h).catch(() => null);
		cache.set(key, hit);
		// A handful is plenty: back and forth between a few books.
		if (cache.size > 12) cache.delete(cache.keys().next().value!);
	}
	return hit;
}

async function draw(src: string, w: number, h: number): Promise<string | null> {
	const img = new Image();
	img.decoding = 'async';
	img.src = src;
	await img.decode();

	const canvas = document.createElement('canvas');
	canvas.width = w;
	canvas.height = h;
	const ctx = canvas.getContext('2d', { willReadFrequently: true });
	if (!ctx) return null;

	// object-fit: cover, grown by OVERFILL around the centre.
	const scale = Math.max(w / img.naturalWidth, h / img.naturalHeight) * OVERFILL;
	const dw = img.naturalWidth * scale;
	const dh = img.naturalHeight * scale;
	ctx.imageSmoothingQuality = 'high';
	ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh);

	const data = ctx.getImageData(0, 0, w, h);
	// CSS blur(r) is a Gaussian with σ = r, and the old scale(1.25) applied after it grew
	// that by OVERFILL. Three box passes of width n have σ² = (n² − 1) / 4.
	const sigma = (BLUR * OVERFILL) / STEP;
	const radius = Math.max(1, Math.round((Math.sqrt(4 * sigma * sigma + 1) - 1) / 2));
	blur(data.data, w, h, radius);
	finish(data.data, w, h);
	ctx.putImageData(data, 0, 0);
	return canvas.toDataURL('image/png');
}

/** Three passes of a box blur, edges clamped, on RGB. */
function blur(px: Uint8ClampedArray, w: number, h: number, r: number) {
	const tmp = new Float32Array(w * h * 3);
	const buf = new Float32Array(w * h * 3);
	for (let i = 0, j = 0; i < px.length; i += 4, j += 3) {
		buf[j] = px[i];
		buf[j + 1] = px[i + 1];
		buf[j + 2] = px[i + 2];
	}
	for (let pass = 0; pass < 3; pass++) {
		boxLine(buf, tmp, w, h, r, 1, w); // rows
		boxLine(tmp, buf, h, w, r, w, 1); // columns
	}
	for (let i = 0, j = 0; i < px.length; i += 4, j += 3) {
		px[i] = buf[j];
		px[i + 1] = buf[j + 1];
		px[i + 2] = buf[j + 2];
	}
}

/**
 * Box-blur `lines` lines of `len` pixels: pixel k of line l is at index l*lineStep + k*step.
 */
function boxLine(src: Float32Array, dst: Float32Array, len: number, lines: number, r: number, step: number, lineStep: number) {
	const n = 2 * r + 1;
	for (let l = 0; l < lines; l++) {
		const base = l * lineStep;
		const at = (k: number) => (base + Math.min(len - 1, Math.max(0, k)) * step) * 3;
		let sr = 0, sg = 0, sb = 0;
		for (let k = -r; k <= r; k++) {
			const i = at(k);
			sr += src[i];
			sg += src[i + 1];
			sb += src[i + 2];
		}
		for (let k = 0; k < len; k++) {
			const o = (base + k * step) * 3;
			dst[o] = sr / n;
			dst[o + 1] = sg / n;
			dst[o + 2] = sb / n;
			const add = at(k + r + 1);
			const drop = at(k - r);
			sr += src[add] - src[drop];
			sg += src[add + 1] - src[drop + 1];
			sb += src[add + 2] - src[drop + 2];
		}
	}
}

/**
 * CSS saturate(), then the old mask baked into alpha: solid down to 45% of the height,
 * fading to nothing at the bottom.
 */
function finish(px: Uint8ClampedArray, w: number, h: number) {
	const s = SATURATE;
	// The saturate() matrix from the Filter Effects spec.
	const m = [
		0.213 + 0.787 * s, 0.715 - 0.715 * s, 0.072 - 0.072 * s,
		0.213 - 0.213 * s, 0.715 + 0.285 * s, 0.072 - 0.072 * s,
		0.213 - 0.213 * s, 0.715 - 0.715 * s, 0.072 + 0.928 * s
	];
	for (let y = 0; y < h; y++) {
		const t = (y + 0.5) / h;
		const alpha = t <= 0.45 ? 255 : Math.round(255 * (1 - (t - 0.45) / 0.55));
		for (let x = 0; x < w; x++) {
			const i = (y * w + x) * 4;
			const r = px[i], g = px[i + 1], b = px[i + 2];
			px[i] = m[0] * r + m[1] * g + m[2] * b;
			px[i + 1] = m[3] * r + m[4] * g + m[5] * b;
			px[i + 2] = m[6] * r + m[7] * g + m[8] * b;
			px[i + 3] = alpha;
		}
	}
}
