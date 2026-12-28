<script lang="ts">
	import { untrack } from 'svelte';
	import DetectedTools from '$lib/components/admin/DetectedTools.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaFormats from '$lib/components/admin/cwa/CwaFormats.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaSelect from '$lib/components/admin/cwa/CwaSelect.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import { formatLocks } from '$lib/cwa-settings';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));
	const config = new ConfigForm(untrack(() => data.config));

	const locks = $derived(formatLocks(form.str('auto_convert_target_format'), form.list('auto_ingest_ignored_formats')));
	const targets = $derived(form.saved.options.target_formats.map((f) => ({ value: f, label: f.toUpperCase() })));
</script>

<svelte:head><title>Conversion · Admin</title></svelte:head>

<ConfigNotices form={config} />

<CwaSection {form} title="Conversion" description="Turn new books into one format, and choose what to keep"
	keys={['auto_convert', 'auto_convert_target_format', 'auto_convert_ignored_formats', 'auto_convert_retained_formats']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5">
		<CwaToggle {form} key="auto_convert" label="Auto-convert" hint="Convert every ingested book to the target format, except the formats set to never convert." />
		<div class="max-w-sm">
			<CwaSelect {form} key="auto_convert_target_format" label="Target format" options={targets}
				hint="Writing metadata into book files only supports EPUB and AZW3; other formats are skipped by it." />
		</div>
		<CwaFormats {form} key="auto_convert_ignored_formats" label="Never convert"
			hint="Books in these formats are imported as they are."
			locked={locks.ignoreLocked} on={(f) => form.list('auto_convert_ignored_formats').includes(f)} lockNote="The target format can’t be ignored" />
		<CwaFormats {form} key="auto_convert_retained_formats" label="Keep the original as well"
			hint="These formats stay in the library next to the converted copy. The target format is always kept; formats ignored on import can’t be."
			locked={locks.retainLocked} on={(f) => locks.retained(f, form.list('auto_convert_retained_formats'))} lockNote="Always kept, or ignored on import" />
	</div>
</CwaSection>

<CwaSection {form} title="Kindle EPUB fixer" description="Repair EPUBs so Amazon’s Send to Kindle accepts them"
	keys={['kindle_epub_fixer']}>
	<CwaToggle {form} key="kindle_epub_fixer" label="Kindle EPUB fixer" hint="Check and fix the encoding and other attributes of every EPUB CWA processes." />
	<p class="mt-2 text-xs text-subtle">Adapted from <a class="text-accent underline" href="https://kindle-epub-fix.netlify.app/" target="_blank" rel="noreferrer">kindle-epub-fix</a> by innocenat.</p>
</CwaSection>

<CwaSection form={config} title="Conversion tools" description="The programs CWA converts and repairs books with, found automatically" keys={['binaries.calibre_options']}>
	<DetectedTools />
	<ConfigText form={config} key="binaries.calibre_options" label="Extra Calibre options" placeholder="--pretty-print" mono
		hint="Added to every conversion. Leave empty for Calibre’s defaults." />
</CwaSection>
