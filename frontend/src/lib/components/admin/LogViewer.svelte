<script lang="ts">
	// A monospace, scrollable log tail that keeps the newest lines in view.
	let { lines, truncated = false, busy = false }: { lines: string[]; truncated?: boolean; busy?: boolean } =
		$props();

	let box = $state<HTMLPreElement>();

	$effect(() => {
		void lines;
		if (box) box.scrollTop = box.scrollHeight;
	});
</script>

{#if truncated}<p class="mb-2 text-xs text-subtle">Showing the end of the log; older lines are cut.</p>{/if}
{#if lines.length}
	<!-- Focusable so the scrollable log can be scrolled from the keyboard. -->
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<pre
		bind:this={box}
		class="max-h-[60vh] overflow-auto rounded-md border border-line bg-bg p-3 font-mono text-xs leading-relaxed whitespace-pre text-muted transition-opacity {busy
			? 'opacity-60'
			: ''}"
		role="region"
		aria-label="Log output"
		tabindex="0">{lines.join('\n')}</pre>
{:else}
	<p class="py-6 text-center text-sm text-muted">{busy ? 'Loading…' : 'This log is empty.'}</p>
{/if}
