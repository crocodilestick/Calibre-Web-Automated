<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { sources, type AdminSource, type SourcesSettings, type SourceTest } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	const config = new ConfigForm(untrack(() => data.config));

	let settings = $state<SourcesSettings>(structuredClone(data.settings));

	/** Apply a fresh settings answer, and let the search bar and nav follow it. */
	function took(next: SourcesSettings) {
		settings = next;
		invalidate('app:session');
	}

	// ---- who may request, Requested shelf ----------------------------------------------
	const general = new Task();
	let generalForm = $state({ uploaders: data.settings.uploaders, requested_shelf: data.settings.requested_shelf, approval: data.settings.approval, ask_everyone: data.settings.ask_everyone, upcoming_everyone: data.settings.upcoming_everyone });
	const generalDirty = $derived(
		generalForm.uploaders !== settings.uploaders || generalForm.requested_shelf !== settings.requested_shelf ||
			generalForm.approval !== settings.approval ||
			generalForm.ask_everyone !== settings.ask_everyone ||
			generalForm.upcoming_everyone !== settings.upcoming_everyone
	);
	async function saveGeneral() {
		const r = await general.run(() => sources.settings.save({ ...generalForm }), 'Saved.');
		if (r) took(r);
	}

	// ---- one source's form -------------------------------------------------------------
	type Form = { name: string; url: string; key: string; enabled: boolean; options: Record<string, boolean> };
	let editing = $state<string | null>(null); // a source id, or 'new:<kind>'
	let form = $state<Form>({ name: '', url: '', key: '', enabled: false, options: {} });
	const save = new Task();
	const test = new Task();
	let result = $state<SourceTest | null>(null);

	const editingSource = $derived(settings.sources.find((s) => s.id === editing) ?? null);
	const newKind = $derived(editing?.startsWith('new:') ? editing.slice(4) : null);
	const kindLabel = (kind: string) => settings.kinds.find((k) => k.kind === kind)?.label ?? kind;
	const kindInfo = (kind: string | null | undefined) => settings.kinds.find((k) => k.kind === kind);

	function edit(s: AdminSource) {
		editing = s.id;
		const options: Record<string, boolean> = {};
		for (const opt of s.info?.options ?? []) options[opt.key] = s.options[opt.key] ?? opt.default;
		form = { name: s.name, url: s.url, key: '', enabled: s.enabled, options };
		result = null;
	}
	function add(kind: string) {
		editing = `new:${kind}`;
		form = { name: kindLabel(kind), url: '', key: '', enabled: false, options: {} };
		result = null;
	}
	const canEnable = $derived(form.url.trim() !== '' && (!!editingSource?.key_set || form.key.trim() !== ''));

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		const body = {
			name: form.name.trim(),
			url: form.url.trim(),
			enabled: form.enabled,
			options: form.options,
			...(form.key.trim() ? { key: form.key.trim() } : {})
		};
		const r = await save.run(
			() => (newKind ? sources.settings.add(newKind, body) : sources.settings.update(editing!, body)),
			'Source saved.'
		);
		if (r) {
			took(r);
			const saved = newKind ? r.sources[r.sources.length - 1] : r.sources.find((s) => s.id === editing);
			if (saved) edit(saved);
		}
	}

	async function runTest() {
		result = null;
		const r = await test.run(() =>
			sources.settings.test({
				...(editingSource ? { source: editingSource.id } : { kind: newKind ?? undefined }),
				url: form.url.trim() || undefined,
				key: form.key.trim() || undefined
			})
		);
		if (r) result = r;
	}

	const ordering = new Task();
	async function move(i: number, delta: number) {
		const ids = settings.sources.map((s) => s.id);
		const j = i + delta;
		if (j < 0 || j >= ids.length) return;
		[ids[i], ids[j]] = [ids[j], ids[i]];
		const r = await ordering.run(() => sources.settings.reorder(ids));
		if (r) took(r);
	}

	const removing = new Task();
	async function remove(s: AdminSource) {
		if (!confirm(`Remove ${s.name}? Requests already made stay in the list.`)) return;
		const r = await removing.run(() => sources.settings.remove(s.id), `${s.name} removed.`);
		if (r) {
			took(r);
			editing = null;
		}
	}
</script>

<svelte:head><title>Integrations · Admin</title></svelte:head>

<Section
	title="Download sources"
	description="Apps you run that can fetch a book and hand it to CWA's ingest folder. CWA's server holds their keys; browsers never see them."
>
	{#snippet actions()}
		<button class="btn-primary" type="button" disabled={!generalDirty || general.busy} onclick={saveGeneral}
			>{general.busy ? 'Saving…' : 'Save'}</button
		>
	{/snippet}
	{#if general.error}<Notice kind="error">{general.error}</Notice>{/if}
	{#if general.done && !generalDirty}<Notice kind="success">{general.done}</Notice>{/if}
	{#if ordering.error}<Notice kind="error">{ordering.error}</Notice>{/if}
	{#if removing.done}<Notice kind="success">{removing.done}</Notice>{/if}

	{#if settings.sources.length}
		{#if settings.sources.length > 1}<p class="mb-2 text-xs text-subtle">Search lists them in this order; the first one opens first.</p>{/if}
		<ul class="mb-4 divide-y divide-line border-y border-line">
			{#each settings.sources as s, i (s.id)}
				<li class="flex flex-wrap items-center justify-between gap-3 py-3">
					<div class="min-w-0">
						<p class="font-semibold">{s.name}</p>
						<p class="truncate text-xs text-subtle">{kindLabel(s.kind)} · {s.url || 'no address yet'}{s.info?.version ? ` · v${s.info.version}` : ''}</p>
					</div>
					<div class="flex shrink-0 items-center gap-2">
						{#if settings.sources.length > 1}
							<div class="flex items-center">
								<button class="btn-ghost size-8 min-h-8 px-0" type="button" disabled={i === 0 || ordering.busy}
									aria-label="Move {s.name} up" title="Show earlier in search" onclick={() => move(i, -1)}
									><Icon name="chevron_down" size={16} class="rotate-180" /></button
								>
								<button class="btn-ghost size-8 min-h-8 px-0" type="button"
									disabled={i === settings.sources.length - 1 || ordering.busy}
									aria-label="Move {s.name} down" title="Show later in search" onclick={() => move(i, 1)}
									><Icon name="chevron_down" size={16} /></button
								>
							</div>
						{/if}
						<span class="chip {s.enabled ? 'border-success/60 text-success' : ''}">{s.enabled ? 'On' : 'Off'}</span>
						<button class="btn-outline" type="button" onclick={() => edit(s)}>Edit</button>
					</div>
				</li>
			{/each}
		</ul>
	{:else}
		<p class="mb-4 text-sm text-muted">
			No sources yet. Until one is added and turned on, nobody sees download search anywhere in CWA.
		</p>
	{/if}

	<div class="flex flex-wrap gap-2">
		{#each settings.kinds as k (k.kind)}
			<button class="btn-outline" type="button" onclick={() => add(k.kind)} title={k.description}>Add {k.label}</button>
		{/each}
	</div>

	<div class="mt-4 divide-y divide-line">
		<Toggle
			bind:checked={generalForm.uploaders}
			label="Let users with upload rights request books"
			hint="Off: only administrators can search sources and request books"
		/>
		<Toggle
			bind:checked={generalForm.approval}
			label="Approve requests before they download"
			hint="Requests from anyone but an administrator wait on the Review page until you approve or decline them"
		/>
		<Toggle
			bind:checked={generalForm.ask_everyone}
			label="Let everyone ask for a book by title"
			hint="Adds the request page for all users, with a form and no download search. Works without a source: you add the book yourself"
		/>
		<Toggle
			bind:checked={generalForm.upcoming_everyone}
			label="Let everyone wait for upcoming books"
			hint="Adds the Upcoming page for all users. A book from someone who can't download by themselves needs your OK once, then CWA looks for it from its release day"
		/>
		<Toggle
			bind:checked={generalForm.requested_shelf}
			label="Put requested books on a Requested shelf"
			hint="Each person's requests land on their own private Requested shelf"
		/>
	</div>
	<p class="mt-3 text-sm text-muted">Everyone's requests are under <a class="text-accent hover:underline" href="{base}/admin/review/requests">Review › Requests</a>.</p>
</Section>

{#if editing}
	<form onsubmit={submit}>
		<Section
			title={editingSource ? editingSource.name : `New ${kindLabel(newKind ?? '')}`}
			description={settings.kinds.find((k) => k.kind === (editingSource?.kind ?? newKind))?.description ?? ''}
		>
			{#snippet actions()}
				{#if editingSource}
					<button class="btn-ghost" type="button" disabled={removing.busy} onclick={() => remove(editingSource)}>Remove</button>
				{/if}
				<button class="btn-ghost" type="button" onclick={() => (editing = null)}>Close</button>
				<button class="btn-primary" type="submit" disabled={save.busy || (form.enabled && !canEnable)}
					>{save.busy ? 'Saving…' : 'Save'}</button
				>
			{/snippet}
			{#if save.error}<Notice kind="error">{save.error}</Notice>{/if}
			{#if save.done}<Notice kind="success">{save.done}</Notice>{/if}

			<div class="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
				<label class="text-sm"
					>Name<WikiHelp label="Name" />
					<input class="input mt-1" bind:value={form.name} maxlength="60" />
				</label>
				<label class="text-sm"
					>Address<WikiHelp label="Address" />
					<input class="input mt-1" bind:value={form.url} autocomplete="off" placeholder={kindInfo(editingSource?.kind ?? newKind)?.url_hint || 'http://my-app:5000'} inputmode="url" />
				</label>
				<label class="text-sm sm:col-span-2"
					>API key<WikiHelp label="API key" />
					<input
						class="input mt-1"
						type="password"
						autocomplete="new-password"
						bind:value={form.key}
						placeholder={editingSource?.key_set ? 'Stored; type to replace' : 'From the app’s settings'}
					/>
				</label>
			</div>
			<div class="mt-4 divide-y divide-line">
				<Toggle
					bind:checked={form.enabled}
					label="Turn this source on"
					hint="Adds it to /get in the search bar for people allowed to request books"
					disabled={!form.enabled && !canEnable}
				/>
				{#each editingSource?.info?.options ?? [] as opt (opt.key)}
					<Toggle
						bind:checked={form.options[opt.key]}
						label={opt.label}
						hint={opt.help}
					/>
				{/each}
			</div>
			{#if editingSource && !editingSource.info}
				<p class="mt-3 text-xs text-subtle">Save with a working address and key to load this source's own options.</p>
			{/if}

			<div class="mt-5 flex flex-wrap items-center gap-3">
				<button
					class="btn-outline"
					type="button"
					disabled={test.busy || !form.url.trim() || (!editingSource?.key_set && !form.key.trim())}
					onclick={runTest}>{test.busy ? 'Checking…' : 'Test connection'}</button
				>
				{#if test.error}<span class="text-sm text-danger">{test.error}</span>{/if}
			</div>
			{#if result}
				<ul class="mt-3 grid gap-1.5 text-sm">
					<li class={result.reachable ? 'text-success' : 'text-danger'}>{result.reachable ? '✓ The source answers' : '✗ The source isn’t answering'}</li>
					{#if result.reachable}
						<li class={result.key_valid ? 'text-success' : 'text-danger'}>{result.key_valid ? '✓ API key accepted' : '✗ API key rejected'}</li>
						{#if result.key_valid}
							<li class={result.ready ? 'text-success' : 'text-danger'}>
								{result.ready ? `✓ Ready${result.info?.name ? ` (${result.info.name}${result.info.version ? ` ${result.info.version}` : ''})` : ''}` : '✗ Not ready'}{result.detail ? `: ${result.detail}` : ''}
							</li>
						{/if}
					{/if}
					{#if result.error}<li class="text-muted">{result.error}</li>{/if}
				</ul>
			{/if}
		</Section>
	</form>
{/if}

<CwaSection form={config} title="Request button" description="Where “Request a book” in the sidebar goes" keys={['features.request_url', 'features.request_label']}
	onsaved={() => invalidate('app:session')}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<ConfigText form={config} key="features.request_url" label="Your own request page" placeholder="https://requests.example.com"
			hint="A form, app or chat you already use: an address, or a path such as /request. Leave empty for CWA’s own page, which shows once there is a source or everyone may ask." />
		<ConfigText form={config} key="features.request_label" label="Button text" placeholder="Request a book" />
	</div>
</CwaSection>
