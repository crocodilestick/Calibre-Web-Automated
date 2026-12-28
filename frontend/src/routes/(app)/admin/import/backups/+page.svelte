<script lang="ts">
	import { untrack } from 'svelte';
	import CwaNumber from '$lib/components/admin/cwa/CwaNumber.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));
</script>

<svelte:head><title>Import backups · Admin</title></svelte:head>

<CwaSection {form} title="Backups" description="Copies CWA keeps under /config/processed_books"
	keys={['auto_backup_imports', 'auto_backup_conversions', 'auto_backup_epub_fixes', 'auto_zip_backups', 'backup_keep_days']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-1 sm:grid-cols-2">
		<CwaToggle {form} key="auto_backup_imports" label="Back up imports" hint="A copy of every imported file goes to processed_books/imported." />
		<CwaToggle {form} key="auto_backup_conversions" label="Back up conversion originals" hint="Originals of converted files go to processed_books/converted." />
		<CwaToggle {form} key="auto_backup_epub_fixes" label="Back up EPUB fixer originals" hint="Originals of EPUBs the Kindle EPUB fixer changed go to processed_books/fixed_originals." />
		<CwaToggle {form} key="auto_zip_backups" label="Zip each day’s backups" hint="Just before midnight, zip the day’s imported, converted and failed files to keep the folders tidy." />
	</div>
	<div class="mt-5">
		<CwaNumber {form} key="backup_keep_days" label="Delete backups after" hint="0 keeps them for good. Covers imports, conversion and EPUB fixer originals, and copies removed as duplicates. Failed files stay: they may be the only copy." />
	</div>
</CwaSection>

<CwaSection {form} title="Unfinished uploads" description="Temporary upload files (.uploading, .part) left in the ingest folder"
	keys={['ingest_stale_temp_minutes', 'ingest_stale_temp_interval']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<CwaNumber {form} key="ingest_stale_temp_minutes" label="Remove after" hint="0 turns the cleanup off." />
		<CwaNumber {form} key="ingest_stale_temp_interval" label="Check every" hint="0 turns the cleanup off." />
	</div>
</CwaSection>
