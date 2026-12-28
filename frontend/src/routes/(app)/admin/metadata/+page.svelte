<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { cwa } from '$lib/api/admin';
	import BookFilesSection from '$lib/components/admin/BookFilesSection.svelte';
	import CommunityProviders from '$lib/components/admin/CommunityProviders.svelte';
	import ProviderSettingsDialog from '$lib/components/admin/ProviderSettingsDialog.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import RankList from '$lib/components/admin/RankList.svelte';
	import ConfigSecret from '$lib/components/admin/config/ConfigSecret.svelte';
	import CwaNumber from '$lib/components/admin/cwa/CwaNumber.svelte';
	import StorePicker from '$lib/components/admin/StorePicker.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import { METADATA_FIELDS, type Provider, STORE_SITES, type StoreSite, addedStores, enabledMap, orderProviders, storeProviderId, withStores } from '$lib/cwa-settings';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));
	const config = new ConfigForm(untrack(() => data.config));

	// The skip text is a niche: shown once it is set, or asked for.
	let skipText = $state(untrack(() => form.str('auto_metadata_ignore_sentinel') !== ''));
	const FILL_MODES = [
		{ fill: true, label: 'Fill gaps', hint: 'Keep what the file came with, and add only what is missing, plus tags.' },
		{ fill: false, label: "Replace what's there", hint: 'The first match overwrites the book; the ones below fill in the rest.' }
	];

	const storesOf = (site: StoreSite) => addedStores(site, form.values[site.setting]);
	const providers = $derived(STORE_SITES.reduce((list, site) => withStores(list, site, storesOf(site)), (form.saved.metadata_providers ?? []) as Provider[]));
	const providerNames = $derived(Object.fromEntries(providers.map((p) => [p.id, p.community ? `${p.name} (community)` : p.name])));
	const providerOrder = $derived(orderProviders(form.values.metadata_provider_hierarchy, providers).map((p) => p.id));
	const providerOn = $derived(enabledMap(form.values.metadata_providers_enabled, providers));
	const configurable = $derived(new Set(providers.filter((p) => p.configurable).map((p) => p.id)));
	// setup state as saved in the popup, ahead of the next settings reload
	let setupNow = $state<Record<string, Provider['setup']>>({});
	const setup = $derived(Object.fromEntries(providers.map((p) => [p.id, p.id in setupNow ? setupNow[p.id] : p.setup ?? null])));
	let settingsFor = $state<string | null>(null);
	// a community provider was installed or removed: the server's provider list and
	// order changed, unsaved edits elsewhere on the page stay
	async function providersChanged() {
		try {
			form.adopt(await cwa.settings.get());
		} catch {
			/* the next page load shows it */
		}
	}

	// Every added store is a provider of its own, listed, ordered and switched like the
	// others and searched by its site's built-in parser. Saved with the section.
	function addStore(site: StoreSite, store: string) {
		const id = storeProviderId(site, store);
		form.set(site.setting, [...storesOf(site), store].join(' '));
		if (!providerOrder.includes(id)) form.set('metadata_provider_hierarchy', [...providerOrder, id]);
		form.set('metadata_providers_enabled', { ...providerOn, [id]: true });
	}
	function removeStore(site: StoreSite, store: string) {
		const id = storeProviderId(site, store);
		form.set(site.setting, storesOf(site).filter((s) => s !== store).join(' '));
		form.set('metadata_provider_hierarchy', providerOrder.filter((p) => p !== id));
	}
</script>

<svelte:head><title>Metadata · Admin</title></svelte:head>

<BookFilesSection {form} {config} />

<CwaSection {form} title="Fetch for new books" description="Look up metadata automatically when a book is imported"
	keys={['auto_metadata_fetch_enabled', 'auto_metadata_smart_application', 'auto_metadata_ignore_sentinel', ...METADATA_FIELDS.map((f) => f.key)]}>
	<CwaToggle {form} key="auto_metadata_fetch_enabled" label="Fetch metadata for new books" hint="Runs in the background once the book is in the library. A match needs the same title and author, or the same ISBN." />

	<fieldset class="mt-5" disabled={!form.bool('auto_metadata_fetch_enabled')}>
		<legend class="mb-2 text-sm">When a book already has metadata<WikiHelp label="When a book already has metadata" /></legend>
		<div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
			{#each FILL_MODES as mode (mode.label)}
				<label class="flex cursor-pointer flex-col rounded-md border border-line px-3 py-2.5 transition-colors hover:border-accent/60 has-[:checked]:border-accent has-[:checked]:bg-surface-2 has-[:disabled]:cursor-default has-[:disabled]:opacity-55 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus">
					<span class="flex items-center gap-2 text-sm font-medium">
						<input type="radio" class="accent-[var(--color-accent)]" name="auto_metadata_smart_application"
							checked={form.bool('auto_metadata_smart_application') === mode.fill}
							onchange={() => form.set('auto_metadata_smart_application', mode.fill)} />
						{mode.label}
					</span>
					<span class="mt-1 text-xs text-subtle">{mode.hint}</span>
				</label>
			{/each}
		</div>
	</fieldset>

	<fieldset class="mt-5">
		<legend class="text-sm">Fields to fetch<WikiHelp label="Fields to fetch" /></legend>
		<p class="mb-2 text-xs text-subtle">Automatic fetching never touches the ones switched off.</p>
		<div class="flex flex-wrap gap-1.5">
			{#each METADATA_FIELDS as f (f.key)}
				<button type="button" class="chip disabled:opacity-50 {form.bool(f.key) ? 'border-accent bg-accent-soft text-accent' : ''}"
					aria-pressed={form.bool(f.key)} onclick={() => form.set(f.key, !form.bool(f.key))}>{f.label}</button>
			{/each}
		</div>
	</fieldset>

	{#if skipText}
		<label class="mt-5 block text-sm" for="auto_metadata_ignore_sentinel">
			<span class="block">Skip books whose description contains<WikiHelp label="Skip books whose description contains" /></span>
			<input id="auto_metadata_ignore_sentinel" class="input mt-1 block w-full max-w-sm font-mono" name="auto_metadata_ignore_sentinel"
				placeholder="[no-metadata-fetch]" value={form.str('auto_metadata_ignore_sentinel')}
				oninput={(e) => form.set('auto_metadata_ignore_sentinel', e.currentTarget.value)} />
			<span class="mt-1 block text-xs text-subtle">Put this text in the description of a book you look after by hand, and automatic fetching leaves it alone. Blank turns it off.</span>
		</label>
	{:else}
		<button type="button" class="mt-4 text-sm text-accent hover:underline" onclick={() => (skipText = true)}>Skip some books…</button>
	{/if}
</CwaSection>

<CwaSection {form} title="Providers" description="Where metadata comes from, for automatic fetching and the book edit page"
	keys={['metadata_provider_hierarchy', 'metadata_providers_enabled', 'cover_download_max_mb', ...STORE_SITES.map((s) => s.setting)]}>
	<div class="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_16rem]">
		<div>
			<p class="text-sm">Provider order and switches<WikiHelp label="Provider order and switches" /></p>
			<p class="mb-2 text-xs text-subtle">For a new book the top provider is asked first, and the ones below fill in what it lacks. <span class="max-sm:hidden">Drag or use the arrows to reorder.</span><span class="sm:hidden">Drag a row by its dots to reorder, or tap the dots for arrows.</span> A provider switched off here is off for everyone, on the edit page too. The wrench opens a provider's own settings, such as an API key.</p>
			{#if providerOrder.length}
				<RankList name="provider" order={providerOrder} labels={providerNames} enabled={providerOn}
					onchange={(o) => form.set('metadata_provider_hierarchy', o)}
					ontoggle={(id, on) => form.set('metadata_providers_enabled', { ...providerOn, [id]: on })}>
					{#snippet note(id: string)}
						{#if setup[id] === 'missing'}
							<button type="button" class="text-xs whitespace-nowrap text-danger sm:chip sm:shrink-0 sm:!border-danger/50 sm:!text-danger"
								title="{providerNames[id] ?? id} can't search until this is set" onclick={() => (settingsFor = id)}>Needs setup</button>
						{:else if setup[id] === 'recommended'}
							<button type="button" class="text-xs whitespace-nowrap text-accent sm:chip sm:shrink-0 sm:!border-accent/50 sm:!text-accent"
								title="Works without it, with limits. Open the settings to add one." onclick={() => (settingsFor = id)}>No key</button>
						{/if}
					{/snippet}
					{#snippet trailing(id: string)}
						{#if configurable.has(id)}
							<button type="button" class="btn-ghost shrink-0 !p-1.5 text-muted hover:text-fg max-sm:size-10"
								aria-label="{providerNames[id] ?? id} settings" title="Settings"
								onclick={() => (settingsFor = id)}><Icon name="wrench" size={15} /></button>
						{/if}
					{/snippet}
				</RankList>
			{:else}
				<Notice kind="error">The server didn't list any metadata providers.</Notice>
			{/if}
		</div>
		<div class="space-y-4 text-sm">
			<CwaNumber {form} key="cover_download_max_mb" label="Cover file size limit" hint="Largest cover image downloaded from a provider or URL." />
			{#each STORE_SITES as site (site.id)}
				<StorePicker {site} stores={storesOf(site)} onadd={(s) => addStore(site, s)} onremove={(s) => removeStore(site, s)} />
			{/each}
		</div>
	</div>
</CwaSection>

<ProviderSettingsDialog bind:providerId={settingsFor} onsaved={(d) => (setupNow = { ...setupNow, [d.id]: d.setup })} />

<div id="community" class="scroll-mt-6">
	<CommunityProviders onchange={providersChanged} />
</div>

<CwaSection form={config} title="Goodreads" description="Author biographies and other books by the author, on author pages" keys={['features.use_goodreads', 'features.goodreads_api_key']}>
	<CwaToggle form={config} key="features.use_goodreads" label="Show author details from Goodreads" hint="Needs an API key from before December 2020: Goodreads gives out no new ones." />
	<div class="mt-3 max-w-sm">
		<ConfigSecret form={config} key="features.goodreads_api_key" label="Goodreads API key" disabled={!config.bool('features.use_goodreads')} />
	</div>
</CwaSection>
