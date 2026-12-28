<script lang="ts">
	// After "Edit one by one" ends: what happened, shown on the page you return to.
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import { editQueue } from '$lib/state/edit-queue.svelte';

	const summary = $derived(page.route.id?.endsWith('/edit') ? null : editQueue.summary);

	$effect(() => {
		if (!summary) return;
		const t = setTimeout(() => editQueue.dismissSummary(), 12000);
		return () => clearTimeout(t);
	});

	function plural(n: number) {
		return `${n} book${n === 1 ? '' : 's'}`;
	}
</script>

{#if summary}
	<div
		class="fixed right-4 bottom-4 z-40 flex max-w-sm items-start gap-3 rounded-card border border-accent/50 bg-surface p-4 shadow-card"
		role="status"
	>
		<span class="mt-0.5 text-accent"><Icon name="circle_check" size={18} /></span>
		<div class="min-w-0 flex-1 text-sm">
			<p class="font-medium">{summary.stopped ? 'Edit queue ended' : 'Edit queue finished'}</p>
			<p class="mt-0.5 text-muted">
				{plural(summary.saved)} changed{summary.skipped ? `, ${summary.skipped} left as they were` : ''}{summary.stopped &&
				summary.total > summary.saved + summary.skipped
					? `, ${summary.total - summary.saved - summary.skipped} not reached`
					: ''}.
			</p>
		</div>
		<button type="button" class="text-subtle hover:text-fg" aria-label="Dismiss" onclick={() => editQueue.dismissSummary()}>
			<Icon name="x" size={16} />
		</button>
	</div>
{/if}
