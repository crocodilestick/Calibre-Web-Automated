<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import UserForm from '$lib/components/admin/UserForm.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { admin } from '$lib/api/admin';
	import { Task } from '$lib/task.svelte';
	import AvatarEditor from '$lib/components/AvatarEditor.svelte';
	import { avatars } from '$api';

	let { data } = $props();

	const danger = new Task();

	// Profile picture; Guest has none. Loaded separately so a missing file never blocks the page.
	let picture = $state<{ id: number; image: string | null } | null>(null);
	$effect(() => {
		const { id, name, anonymous } = data.account;
		picture = null;
		if (anonymous) return;
		avatars.all().then((r) => (picture = { id, image: r.items[name] ?? null })).catch(() => {});
	});
	let confirmDelete = $state(false);

	async function remove() {
		const ok = await danger.run(() => admin.users.remove(data.account.id).then(() => true));
		if (ok) goto(`${base}/admin/users`);
	}
</script>

<svelte:head><title>{data.account.name} · Users</title></svelte:head>

<a href="{base}/admin/users" class="mb-4 inline-block text-sm text-muted hover:text-accent">← All users</a>

{#if picture && picture.id === data.account.id}
	<div class="mb-4 flex items-center gap-4">
		<AvatarEditor username={data.account.name} name={data.account.name} bind:image={picture.image} canEdit size="md"
			self={data.account.id === data.user?.id} />
		<p class="text-xs text-subtle">PNG or JPEG, cropped square to 200 × 200.</p>
	</div>
{/if}

{#key data.account.id}
	<UserForm account={data.account} admin />
{/key}

<Section title="Account actions">
	{#if danger.error}<Notice kind="error">{danger.error}</Notice>{/if}
	{#if danger.done}<Notice kind="success">{danger.done}</Notice>{/if}
	<div class="flex flex-wrap gap-2">
		{#if !data.account.anonymous}
			<button class="btn-outline" disabled={danger.busy}
				onclick={() => danger.run(() => admin.users.resetPassword(data.account.id), 'A new password was e-mailed to the user.')}>
				E-mail a new password
			</button>
		{/if}
		<button class="btn-outline" disabled={danger.busy}
			onclick={() => danger.run(async () => `${(await admin.users.koboSyncReset(data.account.id)).deleted}`).then((n) => n && (danger.done = `Kobo sync reset (${n} entries cleared).`))}>
			Reset Kobo sync
		</button>
		{#if !data.account.anonymous}
			{#if confirmDelete}
				<button class="btn bg-danger text-white" disabled={danger.busy} onclick={remove}>Really delete {data.account.name}</button>
				<button class="btn-ghost" onclick={() => (confirmDelete = false)}>Keep</button>
			{:else}
				<button class="btn-outline text-danger" onclick={() => (confirmDelete = true)}>Delete user</button>
			{/if}
		{/if}
	</div>
</Section>
