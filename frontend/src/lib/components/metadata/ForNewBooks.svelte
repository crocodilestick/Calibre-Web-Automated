<script lang="ts">
	// The switch that turns a change into a rule, in the merge and the delete window.
	let { checked = $bindable(false), hint }: { checked?: boolean; hint: string } = $props();
</script>

<label class="flex cursor-pointer items-start gap-3 rounded-xl border px-3 py-2.5 transition-colors {checked ? 'border-accent/60 bg-accent/10' : 'border-line'}">
	<input type="checkbox" class="mt-0.5 size-4 shrink-0 accent-accent" bind:checked />
	<span class="min-w-0">
		<span class="block text-sm font-medium text-fg">Do this for new books too</span>
		<span class="block text-xs text-subtle [overflow-wrap:anywhere]">{hint}</span>
	</span>
</label>
