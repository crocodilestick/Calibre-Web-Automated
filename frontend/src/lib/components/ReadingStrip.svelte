<script lang="ts">
	// The "reading" strip along the top of a cover or spine. With a known place it is a
	// progress bar: a dim gold track, full gold up to the percentage. Without one it stays a full
	// accent strip, since all we know is that the book was started.
	// `decorative` hides it from screen readers where the parent's label already says it.
	let {
		progress = null,
		decorative = false,
		class: klass = ''
	}: { progress?: number | null; decorative?: boolean; class?: string } = $props();

	const known = $derived(typeof progress === 'number' && Number.isFinite(progress));
	// A sliver stays visible at 0-2 %, so a just-opened book still reads as started.
	const fill = $derived(known ? Math.min(100, Math.max(3, progress as number)) : 100);
	const label = $derived(known ? `Reading, ${Math.round(progress as number)}%` : 'Reading');
</script>

<span
	class="absolute inset-x-0 top-0 h-1.5 overflow-hidden {known ? 'bg-accent/30' : ''} {klass}"
	title={label}
	aria-hidden={decorative || undefined}
	role={known && !decorative ? 'progressbar' : undefined}
	aria-label={known ? 'Reading progress' : undefined}
	aria-valuemin={known ? 0 : undefined}
	aria-valuemax={known ? 100 : undefined}
	aria-valuenow={known ? Math.round(progress as number) : undefined}
>
	<span class="block h-full bg-accent" style="width:{fill}%"></span>
	{#if !decorative}<span class="sr-only">{label}</span>{/if}
</span>
