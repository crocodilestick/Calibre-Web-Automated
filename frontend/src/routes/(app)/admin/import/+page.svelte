<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { review } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import MoveInSection from '$lib/components/admin/MoveInSection.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import ConfigFormats from '$lib/components/admin/config/ConfigFormats.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import CwaFormats from '$lib/components/admin/cwa/CwaFormats.svelte';
	import CwaNumber from '$lib/components/admin/cwa/CwaNumber.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaSelect from '$lib/components/admin/cwa/CwaSelect.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import { AUTOMERGE, formatLocks } from '$lib/cwa-settings';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));
	const config = new ConfigForm(untrack(() => data.config));

	const releasing = new Task();
	let confirming = $state(false);
	async function release() {
		if (await releasing.run(() => review.approveHeld())) await reviewQueue.refresh();
	}
	onMount(() => reviewQueue.refresh());

	const locks = $derived(formatLocks(form.str('auto_convert_target_format'), form.list('auto_ingest_ignored_formats')));
</script>

<svelte:head><title>Import · Admin</title></svelte:head>

<ConfigNotices form={config} />

<CwaSection {form} title="New books" description="What happens to a book that arrives in the ingest folder, the originals folder or by upload"
	onsaved={() => reviewQueue.refresh()}
	keys={['hold_new_books', 'auto_ingest_automerge', 'skip_same_hardcover_id', 'prevent_exact_duplicate_imports', 'auto_ingest_ignored_formats', 'ingest_timeout_minutes']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<div class="sm:col-span-2">
			<CwaToggle {form} key="hold_new_books" label="Hold new books for review"
				hint="New books stay hidden from everyone, on every device, until an admin approves them on the Review page. Automatic sends and requested downloads wait too. Formats added to a book you already have show right away." />
			{#if reviewQueue.held && !form.bool('hold_new_books')}
				<p class="mt-2 text-sm text-muted">
					{reviewQueue.held} book{reviewQueue.held === 1 ? ' is' : 's are'} still hidden, and will be until approved.
					<a class="text-accent" href="{base}/admin/review">Review them</a> or
					<button type="button" class="text-accent underline-offset-2 hover:underline" disabled={releasing.busy} onclick={() => (confirming = true)}>approve all of them</button>.
				</p>
			{/if}
			{#if releasing.error}<Notice kind="error">{releasing.error}</Notice>{/if}
		</div>
		<div class="sm:col-span-2">
			<CwaSelect {form} key="auto_ingest_automerge" label="When an imported book is already in the library" options={AUTOMERGE} />
		</div>
		<div class="sm:col-span-2">
			<CwaToggle {form} key="skip_same_hardcover_id" label="Skip books with the same Hardcover ID"
				hint="Works with “Keep the library copy”. An EPUB or KEPUB with the Hardcover ID, language and format of a book you have is kept in processed_books/duplicates instead of being added, whatever its title."
				disabled={form.str('auto_ingest_automerge') !== 'ignore'} />
		</div>
		<div class="sm:col-span-2">
			<CwaToggle {form} key="prevent_exact_duplicate_imports" label="Skip exact repeat uploads"
				hint="Remembers each imported file by its SHA-256, before conversion or metadata changes. The exact same file arriving again is kept in processed_books/duplicates instead of becoming another book, even when it has no metadata to match on. Always on when there are several libraries: the book you have then joins the library the file was meant for." />
		</div>
		<div class="sm:col-span-2">
			<CwaFormats {form} key="auto_ingest_ignored_formats" label="Ignored formats"
				formats={form.saved.options.ingest_formats}
				hint="Files in these formats are left out of the library during ingest."
				locked={locks.ignoreLocked} on={(f) => form.list('auto_ingest_ignored_formats').includes(f)} lockNote="The target format can’t be ignored" />
		</div>
		<CwaNumber {form} key="ingest_timeout_minutes" label="Processing timeout" hint="Longest one book may take. Files that time out go to the failed backup folder." />
	</div>
	<p class="mt-5 text-sm text-muted">The ingest and originals folders are shown under <a class="text-accent underline" href="{base}/admin/libraries/folders">Libraries › Folders and files</a>.</p>
</CwaSection>

<CwaSection form={config} title="Uploads" description="Adding books from the browser"
	keys={['features.uploading', 'features.upload_formats', 'security.check_extensions']}>
	<CwaToggle form={config} key="features.uploading" label="Allow uploads" hint="For people whose account has the upload permission." />
	<div class="mt-3">
		<ConfigFormats form={config} key="features.upload_formats" label="Formats people can upload" formats={form.saved.options.ingest_formats ?? []}
			hint="With none picked, any file is accepted." disabled={!config.bool('features.uploading')} />
	</div>
	<div class="mt-3">
		<CwaToggle form={config} key="security.check_extensions" label="Check that files are what they claim" hint="Refuses a file whose contents aren’t one of the allowed formats." disabled={!config.bool('features.uploading')} />
	</div>
</CwaSection>

<MoveInSection />

<ConfirmDialog bind:open={confirming} title="Approve every hidden book?" confirmLabel="Approve" onconfirm={release}>
	{reviewQueue.held} book{reviewQueue.held === 1 ? '' : 's'} will show up in the library, and automatic sends that waited for them go out.
</ConfirmDialog>
