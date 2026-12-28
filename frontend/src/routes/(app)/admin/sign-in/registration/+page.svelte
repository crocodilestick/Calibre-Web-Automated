<script lang="ts">
	import { untrack } from 'svelte';
	import { invalidate } from '$app/navigation';
	import { admin, type Domain } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	const form = new ConfigForm(untrack(() => data.config));

	const task = new Task();
	let drafts = $state({ allowed: '', denied: '' });
	let editing = $state<{ id: number; value: string } | null>(null);
	const refresh = () => invalidate('admin:domains');

	async function add(list: 'allowed' | 'denied', e: SubmitEvent) {
		e.preventDefault();
		const domain = drafts[list].trim();
		if (!domain) return;
		if (await task.run(() => admin.domains.add(domain, list === 'allowed'))) {
			drafts[list] = '';
			refresh();
		}
	}

	async function saveEdit(e: SubmitEvent) {
		e.preventDefault();
		if (!editing) return;
		const { id, value } = editing;
		if (await task.run(() => admin.domains.update(id, value.trim()))) {
			editing = null;
			refresh();
		}
	}

	async function remove(d: Domain) {
		await task.run(() => admin.domains.remove(d.id));
		refresh();
	}
</script>

<svelte:head><title>Registration and guests · Admin</title></svelte:head>

<ConfigNotices {form} />

<CwaSection {form} title="Registration" description="Whether people can make their own account" keys={['features.public_registration', 'features.register_email']}>
	<div class="divide-y divide-line">
		<CwaToggle {form} key="features.public_registration" label="Let anyone register" hint="Adds a registration link to the sign-in page. The password arrives by email, so set up the email server first." />
		<CwaToggle {form} key="features.register_email" label="Use the email address as the username" disabled={!form.bool('features.public_registration')} />
	</div>
</CwaSection>

<CwaSection {form} title="Guests" description="Reading the library without an account" keys={['features.anonymous_browsing']}>
	<CwaToggle {form} key="features.anonymous_browsing" label="Browse without signing in" hint="Visitors see what the Guest account may see. Set its permissions under Users." />
</CwaSection>

{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}

{#snippet list(kind: 'allowed' | 'denied', title: string, description: string)}
	<Section {title} {description}>
		<ul class="mb-4 divide-y divide-line">
			{#each data.domains[kind] as d (d.id)}
				<li class="flex items-center gap-2 py-2">
					{#if editing?.id === d.id}
						<form class="flex flex-1 gap-2" onsubmit={saveEdit}>
							<input class="input" bind:value={editing.value} aria-label="Domain" />
							<button class="btn-primary px-3" disabled={task.busy}>Save</button>
							<button type="button" class="btn-ghost px-3" onclick={() => (editing = null)}>Cancel</button>
						</form>
					{:else}
						<span class="flex-1 font-mono text-sm">{d.domain}</span>
						<button class="btn-ghost px-3 py-1" onclick={() => (editing = { id: d.id, value: d.domain })}>Edit</button>
						<button class="btn-ghost px-3 py-1 text-danger" disabled={task.busy} onclick={() => remove(d)}>Remove</button>
					{/if}
				</li>
			{:else}
				<li class="py-3 text-sm text-muted">No domains in this list.</li>
			{/each}
		</ul>
		<form class="flex gap-2" onsubmit={(e) => add(kind, e)}>
			<input class="input" placeholder="example.com or *.example.org" bind:value={drafts[kind]} aria-label="New domain" />
			<button class="btn-primary shrink-0" disabled={task.busy || !drafts[kind].trim()}>Add</button>
		</form>
	</Section>
{/snippet}

<p class="mb-4 text-sm text-muted">These lists decide which email addresses may register while “Let anyone register” is on. Use * and ? as wildcards.</p>
{@render list('allowed', 'Allowed domains', 'Registration is open to these domains')}
{@render list('denied', 'Denied domains', 'Registration is refused for these, even if allowed above')}
