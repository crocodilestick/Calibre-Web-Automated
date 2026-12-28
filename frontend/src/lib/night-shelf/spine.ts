// Stable spine colours for a label (format codes, file names), from a muted
// bookbinding palette that sits well on the Night Shelf green.
const PALETTE = ['#7a2e2a', '#2f4f6b', '#5a4a2a', '#3d5a3b', '#6b3d5c', '#2c5a57', '#7a5a22', '#46406b', '#8a4a2a'];

export function spineColor(label: string): string {
	let h = 0;
	for (let i = 0; i < label.length; i++) h = (h * 31 + label.charCodeAt(i)) >>> 0;
	return PALETTE[h % PALETTE.length];
}

/** Spine height in rem for a byte size, so bigger files stand taller (7-11rem). */
export function spineHeight(bytes: number | null | undefined): number {
	if (!bytes) return 8;
	const mb = bytes / 1_048_576;
	return Math.min(11, 7 + Math.log2(1 + mb) * 0.9);
}
