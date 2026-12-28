<script lang="ts">
	let { kind = 'info', children }: { kind?: 'info' | 'error' | 'success'; children: import('svelte').Snippet } = $props();
	const tone = {
		info: 'border-line text-muted',
		error: 'border-danger/60 text-danger',
		success: 'border-success/60 text-success'
	};
</script>

<div role={kind === 'error' ? 'alert' : 'status'} class="mb-4 rounded-md border bg-surface-2 px-4 py-2.5 text-sm {tone[kind]}">
	{@render children()}
</div>
