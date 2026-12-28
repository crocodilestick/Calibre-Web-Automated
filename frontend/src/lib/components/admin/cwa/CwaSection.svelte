<script lang="ts" generics="Result">
	import type { Snippet } from 'svelte';
	import type { SettingsForm } from '$lib/settings-form';
	import Notice from '../Notice.svelte';
	import Section from '../Section.svelte';

	// A settings section that saves only its own settings, from a CwaForm or a ConfigForm.
	let {
		form,
		title,
		description = '',
		keys,
		onsaved,
		children
	}: {
		form: SettingsForm<Result>;
		title: string;
		description?: string;
		keys: string[];
		onsaved?: (result: Result) => void;
		children: Snippet;
	} = $props();

	const task = $derived(form.task(title));
	const changed = $derived(Object.keys(form.changes(keys)).length);
	const blocked = $derived(form.blocked(keys));
	const custom = $derived(form.nonDefault(keys).length);

	async function save() {
		const r = await form.save(title, keys);
		if (r) onsaved?.(r);
	}
</script>

<Section {title} {description}>
	{#snippet actions()}
		{#if changed}
			<button type="button" class="btn-ghost" disabled={task.busy} onclick={() => form.discard(keys)}>Discard</button>
		{:else if custom}
			<button type="button" class="btn-ghost" title="Fill in the default values; nothing is saved until you press Save"
				onclick={() => form.restoreDefaults(keys)}>Use defaults</button>
		{/if}
		<button type="button" class="btn-primary" disabled={!changed || task.busy || blocked} onclick={save}>
			{task.busy ? 'Saving…' : blocked ? 'Fix to save' : changed ? `Save ${changed} change${changed === 1 ? '' : 's'}` : 'Saved'}
		</button>
	{/snippet}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done && !changed}<Notice kind="success">{task.done}</Notice>{/if}
	{@render children()}
</Section>
