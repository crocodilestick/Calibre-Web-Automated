<script lang="ts">
	import { roleLabel, sidebarKeys, sidebarLabel } from '$lib/labels';
	import { languageName } from '$lib/i18n';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { adminServer, type ViewConfig } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import TagPicker from '$lib/components/admin/TagPicker.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	const cwaForm = new CwaForm(untrack(() => data.settings));

	function toForm(c: ViewConfig) {
		const d = structuredClone(c.new_user_defaults);
		return {
			view: structuredClone(c.view),
			roles: d.roles,
			sidebar: d.sidebar,
			locale: d.locale,
			default_language: d.default_language,
			lists: {
				allowed_tags: [...(d.allowed_tags ?? [])],
				denied_tags: [...(d.denied_tags ?? [])],
				allowed_column_values: (d.allowed_column_values ?? []).join(', '),
				denied_column_values: (d.denied_column_values ?? []).join(', ')
			}
		};
	}

	let choices = $state(data.config.choices);
	let form = $state(toForm(data.config));
	let saved = $state(toForm(data.config));
	const dirty = $derived(JSON.stringify(form) !== JSON.stringify(saved));

	const save = new Task();
	async function submit(e: SubmitEvent) {
		e.preventDefault();
		const split = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);
		const r = await save.run(
			() =>
				adminServer.viewConfig.update({
					view: { ...form.view, theme: Number(form.view.theme), read_column: Number(form.view.read_column), restricted_column: Number(form.view.restricted_column), subtitle_column: Number(form.view.subtitle_column ?? 0) },
					new_user_defaults: {
						roles: form.roles,
						sidebar: form.sidebar,
						locale: form.locale,
						default_language: form.default_language,
						allowed_tags: form.lists.allowed_tags,
						denied_tags: form.lists.denied_tags,
						allowed_column_values: split(form.lists.allowed_column_values),
						denied_column_values: split(form.lists.denied_column_values)
					}
				}),
			'View settings saved.'
		);
		if (r) {
			choices = r.choices;
			form = toForm(r);
			saved = toForm(r);
		}
	}

</script>

<svelte:head><title>View defaults · Admin</title></svelte:head>

<form onsubmit={submit}>
	<div class="sticky top-0 z-10 -mx-1 mb-4 flex flex-wrap items-center justify-end gap-3 bg-bg/90 px-1 py-2 backdrop-blur">
		{#if save.error}<span class="mr-auto text-sm text-danger" role="alert">{save.error}</span>{/if}
		{#if save.done && !dirty}<span class="mr-auto text-sm text-success" role="status">{save.done}</span>{/if}
		<button class="btn-ghost" type="button" disabled={!dirty || save.busy} onclick={() => (form = structuredClone($state.snapshot(saved)))}>Discard</button>
		<button class="btn-primary" type="submit" disabled={!dirty || save.busy}>{save.busy ? 'Saving…' : 'Save'}</button>
	</div>

	<Section title="Library view" description="How the library looks for everyone">
		<div class="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
			<label class="text-sm sm:col-span-2">Site title<WikiHelp label="Site title" />
				<input class="input mt-1" bind:value={form.view.title} />
				<span class="mt-1 block text-xs text-subtle">The name of the catalog in OPDS reading apps.</span>
			</label>
			<label class="text-sm">Books per OPDS page<WikiHelp label="Books per OPDS page" />
				<input class="input mt-1" type="number" min="1" bind:value={form.view.books_per_page} />
			</label>
			<label class="text-sm">Read status column<WikiHelp label="Read status column" />
				<select class="input mt-1" bind:value={form.view.read_column}>
					<option value={0}>None (use CWA's own)</option>
					{#each choices.read_columns as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
				</select>
			</label>
			<label class="text-sm">Restriction column<WikiHelp label="Restriction column" />
				<select class="input mt-1" bind:value={form.view.restricted_column}>
					<option value={0}>None</option>
					{#each choices.restricted_columns as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
				</select>
			</label>
			<label class="text-sm">Subtitle column<WikiHelp label="Subtitle column" />
				<select class="input mt-1" bind:value={form.view.subtitle_column}>
					<option value={0}>None</option>
					{#each choices.subtitle_columns ?? [] as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
				</select>
				<span class="mt-1 block text-xs text-subtle">Shown under the title on the book page.</span>
			</label>
			<label class="text-sm">Custom columns to hide (regex)<WikiHelp label="Custom columns to hide (regex)" />
				<input class="input mt-1 font-mono" bind:value={form.view.columns_to_ignore} />
			</label>
			<label class="text-sm">Title sort regex<WikiHelp label="Title sort regex" />
				<input class="input mt-1 font-mono" bind:value={form.view.title_regex} />
			</label>
		</div>
	</Section>

	<Section title="New user defaults" description="Applied when an account is created">
		<div class="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
			<label class="text-sm">Interface language<WikiHelp label="Interface language" />
				<select class="input mt-1" bind:value={form.locale}>
					{#each choices.locales as l (l)}<option value={l}>{languageName(l)}</option>{/each}
				</select>
			</label>
			<label class="text-sm">Show books in<WikiHelp label="Show books in" />
				<select class="input mt-1" bind:value={form.default_language}>
					<option value="all">All languages</option>
					{#each choices.languages as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
				</select>
			</label>
		</div>
		<h3 class="eyebrow mt-6 mb-1">Permissions</h3>
		<div class="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
			{#each Object.keys(form.roles) as k (k)}
				<Toggle bind:checked={form.roles[k]} label={roleLabel(k)} />
			{/each}
		</div>
		<h3 class="eyebrow mt-6 mb-1">Sidebar</h3>
		<div class="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
			{#each sidebarKeys(Object.keys(form.sidebar)) as k (k)}
				<Toggle bind:checked={form.sidebar[k]} label={sidebarLabel(k)} />
			{/each}
		</div>
		<h3 class="eyebrow mt-6 mb-1">Restrictions</h3>
		<div class="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
			<div class="text-sm">Only show books tagged
				<div class="mt-1"><TagPicker label="Only show books tagged" bind:values={form.lists.allowed_tags} /></div>
			</div>
			<div class="text-sm">Hide books tagged
				<div class="mt-1"><TagPicker label="Hide books tagged" bind:values={form.lists.denied_tags} /></div>
			</div>
			{#each [{ k: 'allowed_column_values', label: 'Allowed custom column values' }, { k: 'denied_column_values', label: 'Denied custom column values' }] as const as { k, label } (k)}
				<label class="text-sm">{label}
					<input class="input mt-1" placeholder="Values, comma separated" bind:value={form.lists[k]} />
				</label>
			{/each}
		</div>
	</Section>
</form>

<CwaSection form={cwaForm} title="Interface" description="Notices in the web app, for everyone"
	keys={['contribute_translations_notifications']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-1 sm:grid-cols-2">
		<CwaToggle form={cwaForm} key="contribute_translations_notifications" label="Translation help notices" hint="Ask people reading CWA in another language to help correct its translation. Each can hide the notice." />
	</div>
</CwaSection>
