<script lang="ts">
	import { untrack } from 'svelte';
	import { invalidate } from '$app/navigation';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';

	/** Admins: the switch for everyone on this server, saved on its own like every Settings section. */
	let { settings }: { settings: ConstructorParameters<typeof CwaForm>[0] } = $props();
	const form = untrack(() => new CwaForm(settings));
</script>

<CwaSection {form} title="KOReader sync for this server" description="Switches sync on or off for every user. Each user then sets up their own devices"
	keys={['koreader_sync_enabled']} onsaved={() => invalidate('koreader:setup')}>
	<CwaToggle {form} key="koreader_sync_enabled" label="KOReader sync" hint="Syncs reading progress with KOReader, Readest and similar apps. Turning it on starts a checksum backfill that can briefly lock metadata.db; restart the container to stop one." />
</CwaSection>
