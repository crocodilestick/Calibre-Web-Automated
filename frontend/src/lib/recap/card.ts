// The shareable recap image: a 1080 x 1350 PNG drawn on a canvas in the browser.
// Nothing leaves the browser; the reader saves or shares the file themselves.
import type { Recap } from '$api';
import { spineFor } from '$lib/spines';
import { plural, rangeLabel } from './shape';

export const CARD_W = 1080;
export const CARD_H = 1350;

const INK = '#ede4cf';
const MUTED = '#9db2a8';
const BRASS = '#e0b04a';
const GROUND = '#0e1a17';
const WOOD = '#3a2a1c';
const WOOD_LIP = '#5a4129';
const SERIF = '"Instrument Serif", Georgia, serif';
const SANS = '"Space Grotesk", system-ui, sans-serif';

const PAD = 80;
const SHELF_TOP = 470;
const SHELF_BOTTOM = 1010;
const GAP = 4;

export interface CardOptions {
	/** Print titles on the spines. Off by default: a shared image then shows no titles. */
	titles: boolean;
	/** Name the most read author and tag. */
	favourites: boolean;
}

interface Placed {
	x: number;
	row: number;
	width: number;
	height: number;
	bg: string;
	fg: string;
	title: string;
}

/** Spines laid out on up to three shelves, shrunk until they fit. */
export function layoutShelves(r: Recap, width = CARD_W - PAD * 2): { placed: Placed[]; rows: number; scale: number } {
	const books = r.finished.books;
	const rowsFor = (scale: number) => {
		const placed: Placed[] = [];
		let x = 0;
		let row = 0;
		for (const b of books) {
			const look = spineFor(b.id, b.title, scale, b.pages);
			if (x + look.width > width && x > 0) {
				row += 1;
				x = 0;
			}
			placed.push({
				x,
				row,
				width: look.width,
				height: look.height,
				bg: look.bg,
				fg: look.fg,
				title: b.title
			});
			x += look.width + GAP;
		}
		return { placed, rows: books.length ? row + 1 : 1 };
	};
	for (let scale = 1.25; scale > 0.3; scale -= 0.05) {
		const rows = rowsFor(scale);
		const rowHeight = (SHELF_BOTTOM - SHELF_TOP) / rows.rows;
		if (rows.rows <= 3 && 240 * scale + 24 <= rowHeight) return { ...rows, scale };
	}
	// Hundreds of books: the smallest spines, extra ones left off the last shelf.
	const smallest = rowsFor(0.3);
	return {
		placed: smallest.placed.filter((p) => p.row < 3),
		rows: Math.min(3, smallest.rows),
		scale: 0.3
	};
}

async function fontsReady() {
	if (typeof document === 'undefined' || !document.fonts) return;
	await Promise.all(
		[`200px ${SERIF}`, `italic 64px ${SERIF}`, `500 24px ${SANS}`, `400 24px ${SANS}`].map((f) =>
			document.fonts.load(f).catch(() => null)
		)
	);
}

function spaced(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, tracking: number) {
	// letterSpacing is missing from older browsers; text is then drawn untracked.
	const c = ctx as CanvasRenderingContext2D & { letterSpacing?: string };
	c.letterSpacing = `${tracking}px`;
	ctx.fillText(text, x, y);
	c.letterSpacing = '0px';
}

export async function drawCard(canvas: HTMLCanvasElement, r: Recap, opts: CardOptions): Promise<void> {
	await fontsReady();
	canvas.width = CARD_W;
	canvas.height = CARD_H;
	const ctx = canvas.getContext('2d');
	if (!ctx) return;

	// Ground and a lamp glow over the top shelf.
	ctx.fillStyle = GROUND;
	ctx.fillRect(0, 0, CARD_W, CARD_H);
	const glow = ctx.createRadialGradient(CARD_W * 0.72, 260, 20, CARD_W * 0.72, 260, 760);
	glow.addColorStop(0, 'rgba(224, 176, 74, 0.16)');
	glow.addColorStop(1, 'rgba(224, 176, 74, 0)');
	ctx.fillStyle = glow;
	ctx.fillRect(0, 0, CARD_W, CARD_H);

	ctx.textBaseline = 'alphabetic';
	ctx.fillStyle = BRASS;
	ctx.font = `500 24px ${SANS}`;
	spaced(ctx, 'YOUR YEAR IN BOOKS', PAD, 132, 5);

	ctx.fillStyle = INK;
	ctx.font = `200px ${SERIF}`;
	ctx.fillText(String(r.year), PAD - 8, 320);

	ctx.fillStyle = BRASS;
	ctx.font = `italic 64px ${SERIF}`;
	const count = r.finished.count;
	ctx.fillText(count ? `${plural(count, 'book')} finished` : 'A quiet year on the shelf', PAD, 404);

	// The shelves.
	const { placed, rows, scale } = layoutShelves(r);
	const rowHeight = (SHELF_BOTTOM - SHELF_TOP) / rows;
	for (let row = 0; row < rows; row++) {
		const base = SHELF_TOP + rowHeight * (row + 1) - 18;
		for (const p of placed.filter((q) => q.row === row)) {
			const x = PAD + p.x;
			const y = base - p.height;
			ctx.fillStyle = p.bg;
			ctx.beginPath();
			ctx.roundRect(x, y, p.width, p.height, [3, 3, 0, 0]);
			ctx.fill();
			// Rounded-cloth light and the head band.
			ctx.fillStyle = 'rgba(0,0,0,0.18)';
			ctx.fillRect(x + p.width - 6 * scale, y, 6 * scale, p.height);
			ctx.fillStyle = 'rgba(255,255,255,0.08)';
			ctx.fillRect(x, y, 2, p.height);
			ctx.globalAlpha = 0.5;
			ctx.fillStyle = p.fg;
			ctx.fillRect(x + p.width * 0.15, y + 12 * scale, p.width * 0.7, Math.max(1, 2 * scale));
			ctx.globalAlpha = 1;
			if (opts.titles && p.width >= 16) {
				ctx.save();
				ctx.beginPath();
				ctx.rect(x, y + 20 * scale, p.width, p.height - 32 * scale);
				ctx.clip();
				ctx.translate(x + p.width / 2, y + p.height - 14 * scale);
				ctx.rotate(-Math.PI / 2);
				ctx.fillStyle = p.fg;
				ctx.font = `${Math.round(17 * scale)}px ${SERIF}`;
				ctx.textBaseline = 'middle';
				ctx.fillText(p.title, 0, 0);
				ctx.restore();
			}
		}
		// Walnut plank with its lip and shadow.
		ctx.save();
		ctx.shadowColor = 'rgba(0,0,0,0.45)';
		ctx.shadowBlur = 26;
		ctx.shadowOffsetY = 16;
		ctx.fillStyle = WOOD;
		ctx.fillRect(PAD - 24, base, CARD_W - PAD * 2 + 48, 14);
		ctx.restore();
		ctx.fillStyle = WOOD_LIP;
		ctx.fillRect(PAD - 24, base, CARD_W - PAD * 2 + 48, 4);
	}

	// Three numbers.
	const stats: [string, string][] = [];
	if (r.finished.pages) stats.push([r.finished.pages.toLocaleString(), 'pages']);
	stats.push([r.authors_count.toLocaleString(), r.authors_count === 1 ? 'author' : 'authors']);
	if (r.streak.days > 1) stats.push([String(r.streak.days), 'day streak']);
	else stats.push([r.active_days.toLocaleString(), r.active_days === 1 ? 'day with books' : 'days with books']);
	if (stats.length < 3 && r.highlights) stats.push([r.highlights.toLocaleString(), 'highlights']);
	const colW = (CARD_W - PAD * 2) / 3;
	stats.slice(0, 3).forEach(([value, label], i) => {
		const x = PAD + colW * i;
		ctx.fillStyle = INK;
		ctx.font = `76px ${SERIF}`;
		ctx.fillText(value, x, 1112);
		ctx.fillStyle = MUTED;
		ctx.font = `500 21px ${SANS}`;
		spaced(ctx, label.toUpperCase(), x + 2, 1148, 3);
	});

	if (opts.favourites) {
		const bits: string[] = [];
		if (r.top_authors[0]) bits.push(`Most read: ${r.top_authors[0].name}`);
		if (r.top_tags[0]) bits.push(`Mostly ${r.top_tags[0].name}`);
		if (bits.length) {
			ctx.fillStyle = INK;
			ctx.font = `italic 38px ${SERIF}`;
			ctx.fillText(fit(ctx, bits.join('  ·  '), CARD_W - PAD * 2), PAD, 1222);
		}
	}

	ctx.fillStyle = MUTED;
	ctx.font = `400 20px ${SANS}`;
	spaced(ctx, 'CALIBRE-WEB AUTOMATED', PAD, 1290, 3);
	if (r.streak.days > 1) {
		const note = `Longest run: ${rangeLabel(r.streak.from, r.streak.to)}`;
		ctx.textAlign = 'right';
		ctx.fillText(note, CARD_W - PAD, 1290);
		ctx.textAlign = 'left';
	}
}

function fit(ctx: CanvasRenderingContext2D, text: string, max: number): string {
	if (ctx.measureText(text).width <= max) return text;
	let cut = text;
	while (cut.length > 1 && ctx.measureText(`${cut}…`).width > max) cut = cut.slice(0, -1);
	return `${cut.trimEnd()}…`;
}

async function cardFile(canvas: HTMLCanvasElement, year: number): Promise<File> {
	const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'));
	if (!blob) throw new Error('The image could not be made.');
	return new File([blob], `my-${year}-in-books.png`, { type: 'image/png' });
}

/** Whether this browser can hand an image to the system share sheet (phones mostly). */
export function canShareImages(): boolean {
	if (typeof navigator === 'undefined' || !navigator.canShare) return false;
	try {
		return navigator.canShare({
			files: [new File([''], 'x.png', { type: 'image/png' })]
		});
	} catch {
		return false;
	}
}

export async function shareCard(canvas: HTMLCanvasElement, year: number): Promise<void> {
	const file = await cardFile(canvas, year);
	try {
		await navigator.share({ files: [file], title: `My ${year} in books` });
	} catch (e) {
		if (!(e instanceof DOMException && e.name === 'AbortError')) throw e;
	}
}

export async function downloadCard(canvas: HTMLCanvasElement, year: number): Promise<void> {
	const file = await cardFile(canvas, year);
	const url = URL.createObjectURL(file);
	const a = document.createElement('a');
	a.href = url;
	a.download = file.name;
	a.click();
	setTimeout(() => URL.revokeObjectURL(url), 1000);
}
