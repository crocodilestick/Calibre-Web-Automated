<script lang="ts">
	import { ApiError } from '$api';

	// A "Test …" button for a connection check that answers { ok, message } (or an API error),
	// with its result shown under it.
	let {
		label,
		run,
		disabled = false,
		hint = ''
	}: {
		label: string;
		run: () => Promise<{ ok: boolean; message: string; sample?: string[] }>;
		disabled?: boolean;
		hint?: string;
	} = $props();

	let busy = $state(false);
	let result = $state<{ ok: boolean; message: string; sample?: string[] } | null>(null);

	async function go() {
		busy = true;
		result = null;
		try {
			result = await run();
		} catch (e) {
			result = { ok: false, message: e instanceof ApiError || e instanceof Error ? e.message : String(e) };
		} finally {
			busy = false;
		}
	}
</script>

<div class="flex flex-col gap-1.5">
	<div class="flex flex-wrap items-center gap-2">
		<button type="button" class="btn-outline text-sm" disabled={disabled || busy} onclick={go} aria-busy={busy}>
			{busy ? 'Testing…' : label}
		</button>
		{#if hint}<span class="text-xs text-subtle">{hint}</span>{/if}
	</div>
	{#if result}
		<p role="status" class="rounded-md border bg-surface-2 px-3 py-2 text-xs break-words {result.ok ? 'border-success/60 text-success' : 'border-danger/60 text-danger'}">
			{result.ok ? '✓' : '✕'} {result.message}
			{#if result.sample?.length}
				<span class="mt-1 block font-mono text-[0.7rem] text-muted">{result.sample.join(' · ')}</span>
			{/if}
		</p>
	{/if}
</div>
