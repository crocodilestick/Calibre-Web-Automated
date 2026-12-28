<script lang="ts">
	// The "To" checkboxes and "Also send to" field of the send dialogs (one book, a series).
	import type { EreaderOptions } from '$api';

	let {
		ereaders,
		chosen = $bindable([]),
		extra = $bindable('')
	}: { ereaders: EreaderOptions; chosen?: string[]; extra?: string } = $props();

	const labels = $derived(Object.fromEntries((ereaders.ereaders ?? []).map((r) => [r.address, r.label])));
</script>

{#if ereaders.emails.length}
	<fieldset class="flex min-w-0 flex-col gap-1">
		<legend class="mb-1 text-xs text-subtle">To</legend>
		{#each ereaders.emails as email (email)}
			<label class="flex min-w-0 items-center gap-2 text-sm">
				<input type="checkbox" class="shrink-0 accent-[var(--color-accent)]" value={email} bind:group={chosen} />
				{#if labels[email]}
					<span class="min-w-0 truncate" title={email}>{labels[email]} <span class="text-subtle">{email}</span></span>
				{:else}
					<span class="min-w-0 truncate" title={email}>{email}</span>
				{/if}
			</label>
		{/each}
	</fieldset>
{/if}
{#if ereaders.allow_additional_emails}
	<label class="flex flex-col gap-1 text-xs text-subtle">
		{ereaders.emails.length ? 'Also send to' : 'Send to'}
		<input class="input" type="text" inputmode="email" placeholder="reader@kindle.com" bind:value={extra} />
	</label>
{/if}
