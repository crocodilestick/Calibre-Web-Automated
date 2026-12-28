<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { auth, type UserProfile } from '$api';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { Task } from '$lib/task.svelte';

	// The per-user Hardcover API token. The server never sends it back, only whether one is set.
	let { profile, onupdated }: { profile: UserProfile; onupdated: (p: UserProfile) => void } = $props();

	const isSet = $derived(profile.profile.hardcover_token_set);
	let token = $state('');
	let editing = $state(false);
	const task = new Task();

	async function save(value: string, message: string) {
		const updated = await task.run(() => auth.updateProfile({ hardcover_token: value }), message);
		if (updated) {
			onupdated(updated);
			token = '';
			editing = false;
		}
	}
	function submit(e: SubmitEvent) {
		e.preventDefault();
		if (token.trim()) save(token.trim(), 'Hardcover token saved.');
	}
</script>

<Section title="Hardcover" description="Your personal Hardcover API token, used for reading progress and metadata">
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}
	{#if isSet && !editing}
		<div class="flex flex-wrap items-center gap-2">
			<span class="chip">Token saved</span>
			<button class="btn-outline" onclick={() => (editing = true)}>Replace</button>
			<button class="btn-ghost text-danger" disabled={task.busy} onclick={() => save('', 'Hardcover token removed.')}>
				{task.busy ? 'Removing…' : 'Remove'}
			</button>
		</div>
	{:else}
		<form class="flex flex-col gap-2 sm:flex-row sm:items-end" onsubmit={submit}>
			<label class="min-w-0 flex-1 text-sm">API token<WikiHelp label="API token" />
				<input class="input mt-1" type="password" bind:value={token} autocomplete="off" spellcheck="false"
					placeholder="Paste from hardcover.app → Settings → API" />
			</label>
			<div class="flex gap-2">
				<button class="btn-primary" disabled={task.busy || !token.trim()}>{task.busy ? 'Saving…' : 'Save token'}</button>
				{#if editing}<button type="button" class="btn-ghost" onclick={() => { editing = false; token = ''; }}>Cancel</button>{/if}
			</div>
		</form>
		{#if !isSet}<p class="mt-2 text-xs text-subtle">No token saved.</p>{/if}
	{/if}
</Section>
