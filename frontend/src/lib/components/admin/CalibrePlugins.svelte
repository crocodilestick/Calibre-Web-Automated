<script lang="ts">
	// Settings > Integrations > calibre plugins: what the server's calibre has installed, whether each
	// one does anything in CWA, and why one doesn't load. Installing goes through calibre itself.
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { auth } from '$api';
	import { calibrePlugins, type CalibrePlugin, type CalibrePlugins } from '$lib/api/admin';
	import Icon from '$lib/components/Icon.svelte';
	import CalibrePluginBrowser from '$lib/components/admin/CalibrePluginBrowser.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';

	const TRUST_KEY = 'cwa-calibre-plugins-ok';
	const IDEAS = 'https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/ideas';
	const HELP = 'https://calibre-web-automated.org/docs/settings/integrations/#help-make-more-plugins-work';

	let data = $state<CalibrePlugins | null>(null);
	let busyName = $state<string | null>(null);
	let browsing = $state(false);
	let pending: (() => void) | null = null;
	let asking = $state(false);
	let removing = $state<CalibrePlugin | null>(null);
	let confirmRemove = $state(false);
	let dragging = $state(false);
	let drafts = $state<Record<string, string>>({});
	let input = $state<HTMLInputElement>();
	const load = new Task();
	const act = new Task();

	const readable = $derived((data?.waiting ?? []).filter((w) => w.readable));

	async function refresh(force = false) {
		const r = await load.run(() => calibrePlugins.get(force));
		if (r) data = r;
	}
	/** Turning on what a plugin adds to CWA shows or hides its page in the sidebar. */
	async function shown() {
		try {
			session.user = await auth.me();
		} catch {
			/* the next page load has it */
		}
	}
	onMount(() => refresh());

	function pick(files: FileList | null | undefined) {
		const picked = [...(files ?? [])];
		if (input) input.value = '';
		if (picked.length) ask(() => install(picked));
	}

	/** Once per browser, say what a plugin is before adding the first one. */
	function ask(then: () => void) {
		let trusted = false;
		try {
			trusted = localStorage.getItem(TRUST_KEY) === '1';
		} catch {
			/* private mode */
		}
		if (trusted) then();
		else {
			pending = then;
			asking = true;
		}
	}

	function trust() {
		try {
			localStorage.setItem(TRUST_KEY, '1');
		} catch {
			/* private mode */
		}
		pending?.();
		pending = null;
	}

	async function download(name: string, title: string) {
		const version = data?.updates[name];
		busyName = name;
		const r = await act.run(() => calibrePlugins.download(name), version ? `${title} is updated to ${version}.` : `${title} is installed.`);
		busyName = null;
		if (r) {
			data = r;
			await shown();
		}
	}

	async function install(files: File[]) {
		const r = await act.run(() => calibrePlugins.install(files));
		if (!r) return;
		data = r;
		await shown();
		const parts = [];
		if (r.added.length) parts.push(`Installed ${r.added.join(', ')}.`);
		if (r.settings_files) parts.push(`Copied ${r.settings_files} settings file${r.settings_files === 1 ? '' : 's'}.`);
		act.done = parts.join(' ');
	}

	async function change(p: CalibrePlugin, what: { enabled?: boolean; customization?: string }, done: string) {
		busyName = p.name;
		const r = await act.run(() => calibrePlugins.update(p.name, what), done);
		busyName = null;
		if (r) {
			data = r;
			delete drafts[p.name];
			await shown();
		}
	}

	async function remove() {
		const p = removing;
		if (!p) return;
		busyName = p.name;
		const r = await act.run(() => calibrePlugins.remove(p.name), `${p.name} is removed.`);
		busyName = null;
		if (r) {
			data = r;
			await shown();
		}
	}

	async function retry() {
		const r = await act.run(() => calibrePlugins.retry());
		if (!r) return;
		data = r;
		const n = r.retried?.length ?? 0;
		act.done = `${n} file${n === 1 ? '' : 's'} sent back to the ingest folder.`;
	}

	/** Of any use here: calibre runs it on books, or CWA uses it itself. */
	const useful = (p: CalibrePlugin) => p.runs.length > 0 || !!p.feature;
	const HOOKS: Record<string, string> = { import: 'on import', convert: 'on conversion', added: 'after a book is added' };
	function does(p: CalibrePlugin) {
		if (p.feature) return p.feature;
		const types = p.file_types.includes('*') ? 'every format' : p.file_types.map((t) => t.toUpperCase()).join(', ');
		if (p.runs.includes('input')) return `Opens ${types} for conversion`;
		if (p.runs.includes('output')) return `Writes ${types} when converting`;
		if (p.runs.includes('metadata')) return `Reads or writes metadata in ${types}`;
		const slow = p.enabled && p.runs.includes('added') ? '. Imports are slower while it is on' : '';
		return `Runs ${p.runs.map((r) => HOOKS[r] ?? r).join(' and ')}${types ? `: ${types}` : ''}${slow}`;
	}
</script>

<Section
	title="Calibre plugins"
	description="Small programs from other people that change books as they are imported or converted, or add formats such as ACSM and KFX. Most libraries need none."
>
	{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
	{#if act.done}<Notice kind="success">{act.done}</Notice>{/if}
	{#if load.error}<Notice kind="error">{load.error}</Notice>{/if}
	{#if data?.error}<Notice kind="error">{data.error}</Notice>{/if}
	{#if data?.notice}<Notice kind="info">{data.notice}</Notice>{/if}
	{#each data?.problems ?? [] as p (p.file)}
		<Notice kind="error"><span class="font-medium">{p.file}</span> can't be used: {p.error}</Notice>
	{/each}

	{#if data?.waiting.length}
		<Notice kind="info">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<span class="min-w-0 break-words">
					{data.waiting.length} file{data.waiting.length === 1 ? '' : 's'} failed to import in a format that needs a plugin:
					{data.waiting.slice(0, 3).map((w) => w.file).join(', ')}{data.waiting.length > 3 ? '…' : ''}
				</span>
				{#if readable.length}
					<button class="btn-primary" disabled={act.busy} onclick={retry}>Try again</button>
				{:else}
					<span class="text-xs text-subtle">No installed plugin reads {data.waiting.length === 1 ? 'it' : 'them'} yet.</span>
				{/if}
			</div>
		</Notice>
	{/if}

	{#if !data && load.busy}
		<p class="text-sm text-muted">Asking Calibre…</p>
	{:else if data && !data.available}
		<p class="text-sm text-muted">Calibre isn't installed on this server, so there is nothing to add plugins to.</p>
	{:else if data}
		<div class="grid grid-cols-1 gap-x-6 gap-y-5 md:grid-cols-3">
			<div>
				<h3 class="flex items-center gap-2 font-medium"><Icon name="monitor" size={18} class="shrink-0 text-accent" />Why most don't work here</h3>
				<p class="mt-1.5 text-sm text-muted">
					Calibre plugins are made for Calibre's desktop app, and most add buttons or windows to it. CWA runs Calibre on a server, where
					there is no window. Others do a job CWA already does itself, such as finding book details.
				</p>
			</div>
			<div>
				<h3 class="flex items-center gap-2 font-medium"><Icon name="alert" size={18} class="shrink-0 text-accent" />You install at your own risk</h3>
				<p class="mt-1.5 text-sm text-muted">
					Plugins come from third parties. The CWA project doesn't write them or check their code. A plugin runs on your server and can
					read, change or delete your books and settings, so add only ones you trust and keep a backup.
				</p>
			</div>
			<div>
				<h3 class="flex items-center gap-2 font-medium"><Icon name="users" size={18} class="shrink-0 text-accent" />Help us support more</h3>
				<p class="mt-1.5 text-sm text-muted">
					We're still working on making more plugins useful in CWA, and we'd love your help.
					<a class="text-accent underline underline-offset-4" href={IDEAS} target="_blank" rel="noopener noreferrer">Tell us which one you miss</a>, or
					<a class="text-accent underline underline-offset-4" href={HELP} target="_blank" rel="noopener noreferrer">see how to add one</a>.
				</p>
			</div>
		</div>
	{/if}
</Section>

{#if data?.available}
	<Section title="Installed plugins">
		{#snippet actions()}
			<button class="btn-ghost text-xs" disabled={load.busy} onclick={() => refresh(true)}>
				{load.busy ? 'Checking…' : 'Check again'}
			</button>
		{/snippet}

		{#if data.plugins.length}
			<ul class="-my-3 divide-y divide-line">
				{#each data.plugins as p (p.name)}
					<li class="py-3">
						<div class="flex flex-wrap items-start justify-between gap-3">
							<div class="min-w-0 flex-1 basis-60 {p.enabled || p.error ? '' : 'opacity-60'}">
								<p class="text-sm">
									<span class="font-medium">{p.name}</span>
									{#if p.version}<span class="ml-1 text-xs text-subtle">{p.version}</span>{/if}
									{#if p.error}<span class="chip ml-1 text-[0.65rem] text-danger">doesn't load</span>
									{:else if !p.enabled}<span class="chip ml-1 text-[0.65rem] text-subtle">off</span>
									{:else if !useful(p)}<span class="chip ml-1 text-[0.65rem] text-subtle">desktop only</span>{/if}
									{#if data.updates[p.name]}<span class="chip ml-1 text-[0.65rem] text-accent">update {data.updates[p.name]}</span>{/if}
								</p>
								{#if p.error}
									<p class="mt-0.5 text-xs break-words text-danger">{p.error}</p>
								{:else}
									{#if p.description}<p class="mt-0.5 line-clamp-3 text-sm break-words text-muted">{p.description}</p>{/if}
									<p class="mt-0.5 text-xs text-subtle">
										{useful(p) ? does(p) : 'Adds to Calibre’s desktop window. It does nothing in CWA.'}{p.author ? ` · by ${p.author}` : ''}
									</p>
									{#if p.feature && p.enabled && session.user?.features?.web_stories}
										<p class="mt-1 text-sm"><a class="text-accent underline underline-offset-4" href="{base}/stories">Open Web stories</a></p>
									{/if}
								{/if}
							</div>
							<div class="flex gap-2">
								{#if data.updates[p.name] && data.upload_allowed && (useful(p) || p.error)}
									<button class="btn-primary" disabled={act.busy} aria-label="Update {p.name}" onclick={() => download(p.name, p.name)}>
										{busyName === p.name ? 'Working…' : 'Update'}
									</button>
								{/if}
								{#if !p.error && useful(p)}
									<button class="btn-outline" disabled={act.busy} aria-label="{p.enabled ? 'Turn off' : 'Turn on'} {p.name}"
										onclick={() => change(p, { enabled: !p.enabled }, `${p.name} is ${p.enabled ? 'off' : 'on'}.`)}>
										{busyName === p.name ? 'Working…' : p.enabled ? 'Turn off' : 'Turn on'}
									</button>
								{/if}
								<button class="btn-outline" disabled={act.busy} aria-label="Remove {p.name}"
									onclick={() => { removing = p; confirmRemove = true; }}>Remove</button>
							</div>
						</div>
						{#if p.enabled && !p.error && p.desktop_settings}
							<p class="mt-2 text-xs text-muted">
								Its settings window opens only in Calibre on a computer. Set it up there, then add its settings file or your
								zipped plugins folder below.
							</p>
						{:else if p.enabled && !p.error && p.runs.length && p.customization_help !== null}
							<form class="mt-2 max-w-lg" onsubmit={(e) => { e.preventDefault(); change(p, { customization: drafts[p.name] ?? p.customization }, `Saved the settings of ${p.name}.`); }}>
								<label class="block text-xs text-muted" data-search="skip">
									{p.customization_help.replace(/<[^>]+>/g, ' ').trim() || 'Settings'}
									<span class="mt-1 flex gap-2">
										<input class="input w-full" value={drafts[p.name] ?? p.customization}
											oninput={(e) => (drafts[p.name] = e.currentTarget.value)} />
										<button class="btn-outline" disabled={act.busy || (drafts[p.name] ?? p.customization) === p.customization}>Save</button>
									</span>
								</label>
							</form>
						{/if}
					</li>
				{/each}
			</ul>
		{:else if !data.problems.length}
			<p class="text-sm text-muted">None yet.</p>
		{:else}
			<p class="text-sm text-muted">None that load. See the message above.</p>
		{/if}

		<p class="mt-5 border-t border-line pt-3 text-xs text-subtle">
			Plugins live in <span class="font-mono break-all">{data.folder}</span>. A .zip copied there by hand is picked up too.
		</p>
	</Section>

	{#if data.upload_allowed}
		<Section title="Add plugins" description="From Calibre's own plugin server, or a file you have.">
			{#if browsing}
				<CalibrePluginBrowser installed={data.plugins.map((p) => p.name)} busy={act.busy} {busyName}
					oninstall={(p) => ask(() => download(p.name, p.title))} onclose={() => (browsing = false)} />
			{/if}
			<div
				role="group" aria-label="Add a Calibre plugin"
				class="rounded-card border border-dashed px-4 py-6 text-center {browsing ? 'mt-6' : ''} {dragging ? 'border-accent bg-surface-2' : 'border-line'}"
				ondragover={(e) => { e.preventDefault(); dragging = true; }}
				ondragleave={() => (dragging = false)}
				ondrop={(e) => { e.preventDefault(); dragging = false; pick(e.dataTransfer?.files); }}
			>
				<input bind:this={input} type="file" multiple accept=".zip,.json" class="sr-only" tabindex="-1" aria-hidden="true"
					data-testid="plugin-file" onchange={(e) => pick(e.currentTarget.files)} />
				<div class="flex flex-wrap justify-center gap-2">
					{#if !browsing}<button class="btn-primary" onclick={() => (browsing = true)}>Browse plugins</button>{/if}
					<button class="btn-outline" disabled={act.busy} onclick={() => input?.click()}>
						<Icon name="upload" size={16} />{act.busy && !busyName ? 'Installing…' : 'Add a file'}
					</button>
				</div>
				<p class="mt-3 text-sm text-muted">{browsing ? 'Not in the list? Drop a plugin’s .zip here.' : 'Browse Calibre’s own list, or drop a plugin’s .zip here.'}</p>
				<p class="mx-auto mt-1 max-w-prose text-xs text-subtle">
					Moving from Calibre on a computer? Zip its plugins folder and drop that: plugins and their settings come along.
					In Calibre it's under Preferences › Miscellaneous › Open Calibre configuration folder.
				</p>
			</div>
		</Section>
	{/if}
{/if}

<ConfirmDialog bind:open={asking} title="Install this plugin?" confirmLabel="Install at my own risk" onconfirm={trust}>
	<p class="text-sm">
		Plugins are programs from third parties. The CWA project doesn't write them or check their code. This one will run on your
		server with the same access as CWA, and can read, change or delete your books and settings.
	</p>
	<p class="mt-2 text-sm">You install it at your own risk. Add only plugins you trust, and keep a backup.</p>
	<p class="mt-2 text-sm text-muted">You won't be asked again on this browser.</p>
</ConfirmDialog>

<ConfirmDialog bind:open={confirmRemove} title="Remove {removing?.name ?? 'plugin'}?" confirmLabel="Remove" danger onconfirm={remove}>
	Its zip is deleted from the plugins folder. Its settings stay, in case you install it again.
</ConfirmDialog>
