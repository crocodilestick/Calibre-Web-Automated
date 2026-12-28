<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { replaceState } from '$app/navigation';
	import { auth, type UserProfile } from '$api';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { Task, humanize } from '$lib/task.svelte';
	import { base } from '$app/paths';
	import { oauthHref } from '$lib/oauth';

	// OAuth providers. Linking runs the provider's flow (a full page navigation) and
	// comes back to this page; unlinking is an API call.
	let { profile, onupdated }: { profile: UserProfile; onupdated: (p: UserProfile) => void } = $props();

	const providers = $derived(profile.profile.oauth_providers);
	let pending = $state<string | null>(null);
	const task = new Task();
	let problem = $state('');
	let top = $state<HTMLElement>();

	const REASONS: Record<string, string> = {
		taken: 'That login is already linked to another CWA account, so it can’t be linked here.',
		email_taken: 'Another CWA account uses that login’s email address, so it can’t be linked here.',
		cancelled: 'Linking was cancelled or refused at the provider.',
		unfinished: 'Linking didn’t finish. Please try again.',
		failed: 'The account couldn’t be linked. Try again, or ask an administrator to look in CWA’s log.'
	};

	// A link that failed comes back here with ?link_error=; take it off so a reload starts clean.
	onMount(() => {
		const code = page.url.searchParams.get('link_error');
		if (!code) return;
		// A phone can open the provider's return twice: the first links, the second ends up here.
		const name = page.url.searchParams.get('link_provider');
		const done = code === 'unfinished' && providers.some((p) => p.name === name && p.linked);
		if (!done) problem = REASONS[code] ?? REASONS.failed;
		const url = new URL(page.url);
		url.searchParams.delete('link_error');
		url.searchParams.delete('link_provider');
		// The router isn't ready while the page mounts.
		setTimeout(() => {
			replaceState(url, page.state);
			top?.scrollIntoView({ block: 'center' });
		});
	});

	async function unlink(id: string, name: string) {
		pending = id;
		const updated = await task.run(() => auth.unlinkOAuth(id), `Unlinked from ${name}.`);
		pending = null;
		if (updated) onupdated(updated);
	}
</script>

<div bind:this={top}>
<Section title="Linked accounts" description="Sign in with an account from another service">
	{#if problem}<Notice kind="error">{problem}</Notice>{/if}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}
	{#if providers.length === 0}
		<Notice>No sign-in providers are set up on this server.</Notice>
	{:else}
		<ul class="divide-y divide-line">
			{#each providers as p (p.id)}
				<li class="flex flex-wrap items-center justify-between gap-2 py-2.5">
					<span class="min-w-0">
						<span class="block text-sm">{p.label ?? humanize(p.name)}</span>
						<span class="block text-xs {p.linked ? 'text-success' : 'text-subtle'}">{p.linked ? 'Linked' : 'Not linked'}</span>
					</span>
					{#if p.linked}
						<button class="btn-outline" disabled={task.busy} onclick={() => unlink(p.id, p.label ?? humanize(p.name))}>
							{pending === p.id ? 'Unlinking…' : 'Unlink'}
						</button>
					{:else if p.link_url}
						<a class="btn-primary" href={oauthHref(p.link_url, `${base}/settings`)} data-sveltekit-reload rel="external">Link</a>
					{:else}
						<span class="text-xs text-subtle">Unavailable</span>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</Section>
</div>
