<script lang="ts">
	import qrcode from 'qrcode-generator';

	/**
	 * A QR code drawn as inline SVG: dark ink modules on a cream card, with the 4-module
	 * quiet zone the spec asks for. Dark-on-light in both themes, because some scanner
	 * apps can't read inverted codes.
	 */
	let {
		value,
		label = 'QR code',
		size = 192,
		class: klass = ''
	}: { value: string; label?: string; size?: number; class?: string } = $props();

	const QUIET = 4;

	const code = $derived.by(() => {
		try {
			const qr = qrcode(0, 'M');
			qr.addData(value);
			qr.make();
			const count = qr.getModuleCount();
			let d = '';
			for (let r = 0; r < count; r++) {
				for (let c = 0; c < count; c++) {
					if (qr.isDark(r, c)) d += `M${c + QUIET} ${r + QUIET}h1v1h-1z`;
				}
			}
			return { d, dim: count + QUIET * 2 };
		} catch {
			return null; // data too long for any QR version
		}
	});
</script>

{#if code}
	<svg
		class="block rounded-md {klass}"
		width={size}
		height={size}
		viewBox="0 0 {code.dim} {code.dim}"
		role="img"
		aria-label={label}
		shape-rendering="crispEdges"
		xmlns="http://www.w3.org/2000/svg"
	>
		<title>{label}</title>
		<rect width={code.dim} height={code.dim} fill="#EDE4CF" />
		<path d={code.d} fill="#0E1A17" />
	</svg>
{/if}
