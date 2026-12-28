<script lang="ts">
	import { untrack } from 'svelte';
	import GdriveSection from '$lib/components/admin/GdriveSection.svelte';
	import OriginalsSection from '$lib/components/admin/OriginalsSection.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigPath from '$lib/components/admin/config/ConfigPath.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';

	let { data } = $props();
	const form = new ConfigForm(untrack(() => data.config));
</script>

<svelte:head><title>Folders and files · Admin</title></svelte:head>

<ConfigNotices {form} />

<CwaSection {form} title="Library folder" description="Where your Calibre library lives on the server. Saving reconnects the database"
	keys={['library.calibre_dir', 'library.split_library', 'library.split_library_dir']}>
	<div class="space-y-5">
		<ConfigPath {form} key="library.calibre_dir" label="Calibre library" folder hint="The folder that holds metadata.db." />
		<div>
			<CwaToggle {form} key="library.split_library" label="Keep book files somewhere else" hint="metadata.db stays in the folder above and the books live in another one, for example on a network share." />
			{#if form.bool('library.split_library')}
				<div class="mt-3"><ConfigPath {form} key="library.split_library_dir" label="Book files folder" folder /></div>
			{/if}
		</div>
	</div>
</CwaSection>

<OriginalsSection />

<CwaSection {form} title="File names" description="How CWA names the folders and files of new books" keys={['features.unicode_filename']}>
	<CwaToggle {form} key="features.unicode_filename" label="Use plain English letters" hint="“Émile Zola” becomes “Emile Zola” on disk. For drives and devices that have trouble with accents and other scripts. Titles and authors in CWA stay as they are." />
</CwaSection>

<GdriveSection status={data.gdrive} />
