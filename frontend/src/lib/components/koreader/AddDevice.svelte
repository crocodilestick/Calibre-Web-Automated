<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { koreader, type SyncPassword } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import CopyRow from './CopyRow.svelte';

	/** Makes a sync password for one reading app and shows it once. */
	let { enabled, more = false }: { enabled: boolean; more?: boolean } = $props();
	let created = $state<{ password: string; item: SyncPassword } | null>(null);
	let name = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	async function add(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		error = null;
		try {
			created = await koreader.addPassword(name.trim() || 'Reading device');
			name = '';
			await invalidate('koreader:setup');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Something went wrong. Try again.';
		} finally {
			busy = false;
		}
	}
</script>

{#if created}
	<CopyRow label={`Sync password for ${created.item.name}`} value={created.password} />
	<Notice kind="success">Enter it in your reading app now: it won't be shown again once you leave this page.</Notice>
{/if}
{#if error}<Notice kind="error">{error}</Notice>{/if}
<form class="flex flex-wrap items-end gap-2" onsubmit={add}>
	<label class="min-w-0 flex-1 basis-full text-sm sm:basis-0"
		>{more ? 'Another device' : 'Device name'}
		<input class="input mt-1 min-h-10" maxlength="60" placeholder="Kobo Clara, Phone…" bind:value={name} />
	</label>
	<button class="btn-primary" disabled={!enabled || busy}>
		{busy ? 'Creating…' : 'Create sync password'}
	</button>
</form>
