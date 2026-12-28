<script lang="ts" module>
	/** At scale 1, in px. */
	export const NEXT_SPINE_WIDTH = 46;
</script>

<script lang="ts">
	// The announced next book, as a gap on the shelf in the shape of a spine. A press shows its details.
	import type { NextInSeries } from '$api';
	import { surname } from '$lib/spines';

	let { book, scale = 1, target }: { book: NextInSeries; scale?: number; /** Id of the details. */ target: string } = $props();
	const label = $derived(`Next: ${book.title}`);
</script>

<button
	type="button"
	title={label}
	aria-label={label}
	onclick={() => document.getElementById(target)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })}
	class="ml-2 flex shrink-0 flex-col items-center justify-between rounded-t-[3px] border-[1.5px] border-b-0 border-dashed border-accent bg-accent/5 py-3 text-accent transition-colors hover:bg-accent/15"
	style="width:{Math.round(NEXT_SPINE_WIDTH * scale)}px;height:{Math.round(196 * scale)}px"
>
	<span class="h-0.5 w-[70%] bg-current opacity-50" aria-hidden="true"></span>
	<span class="max-h-[64%] rotate-180 overflow-hidden font-serif leading-none whitespace-nowrap [writing-mode:vertical-rl]" style="font-size:{Math.round(16 * scale)}px" aria-hidden="true">{book.title}</span>
	<span class="max-h-[26%] rotate-180 overflow-hidden text-[0.55rem] tracking-[0.1em] whitespace-nowrap uppercase opacity-75 [writing-mode:vertical-rl]" aria-hidden="true">{surname(book.authors)}</span>
</button>
