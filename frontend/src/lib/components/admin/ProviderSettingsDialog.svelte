<script lang="ts">
	import { providerSettings, type ProviderSettingField, type ProviderSettings, type ProviderTestResult } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { Task } from '$lib/task.svelte';

	// The settings a metadata provider declares in its file (API keys, contact
	// addresses, options), opened from the wrench next to it in the provider list.
	// Saved on its own, straight away, apart from the section's Save button.
	let {
		providerId = $bindable(null),
		onsaved
	}: { providerId?: string | null; onsaved?: (data: ProviderSettings) => void } = $props();

	let dialog = $state<HTMLDialogElement>();
	let info = $state<ProviderSettings | null>(null);
	let values = $state<Record<string, unknown>>({});
	// password fields: what was typed (empty = keep), and which ones to clear
	let secrets = $state<Record<string, string>>({});
	let clear = $state<Record<string, boolean>>({});
	const load = new Task();
	const save = new Task();
	const testing = new Task();
	let tested = $state<ProviderTestResult | null>(null);

	function adopt(data: ProviderSettings) {
		info = data;
		values = Object.fromEntries(data.fields.filter((f) => f.type !== 'password').map((f) => [f.key, f.value ?? (f.type === 'bool' ? false : '')]));
		secrets = {};
		clear = {};
		tested = null;
	}

	$effect(() => {
		if (!dialog) return;
		const id = providerId;
		if (id && !dialog.open) {
			info = null;
			dialog.showModal();
			load.run(() => providerSettings.get(id)).then((d) => d && providerId === id && adopt(d));
		} else if (!id && dialog.open) dialog.close();
	});

	function changes(): Record<string, unknown> {
		if (!info) return {};
		const out: Record<string, unknown> = {};
		for (const f of info.fields) {
			if (f.type === 'password') {
				if (clear[f.key]) out[f.key] = null;
				else if (secrets[f.key]?.trim()) out[f.key] = secrets[f.key].trim();
				continue;
			}
			const now = values[f.key];
			const was = f.value ?? (f.type === 'bool' ? false : '');
			if (now === was) continue;
			if (f.type === 'number') out[f.key] = now === '' || now === null ? null : Number(now);
			else out[f.key] = now === '' ? null : now;
		}
		return out;
	}
	const pending = $derived(info ? Object.keys(changes()).length : 0);

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		if (!info || !pending) return;
		const result = await save.run(() => providerSettings.save(info!.id, changes()), 'Saved.');
		if (result) {
			adopt(result);
			onsaved?.(result);
		}
	}

	async function runTest() {
		if (!info) return;
		tested = null;
		const id = info.id;
		const result = await testing.run(() => providerSettings.test(id, changes()));
		if (result && providerId === id) tested = result;
	}

	function envNote(f: ProviderSettingField) {
		return f.from_env ? `Using ${f.env} from the server environment until you save a value here.` : '';
	}
</script>

<dialog
	bind:this={dialog}
	onclose={() => {
		providerId = null;
		save.done = '';
		save.error = '';
		testing.error = '';
		tested = null;
	}}
	aria-labelledby="provider-settings-title"
	class="m-auto w-[min(32rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
>
	<form class="p-5" onsubmit={submit}>
		<h2 id="provider-settings-title" class="font-serif text-xl">{info?.name ?? 'Provider'} settings</h2>
		{#if load.busy && !info}
			<p class="mt-3 text-sm text-muted">Loading…</p>
		{:else if load.error}
			<div class="mt-3"><Notice kind="error">{load.error}</Notice></div>
		{:else if info}
			{#if info.help || info.link}
				<p class="mt-2 text-sm text-muted">
					{info.help}
					{#if info.link}<a class="underline" href={info.link} target="_blank" rel="noopener noreferrer">{info.help ? 'Get one here' : info.link}</a>{/if}
				</p>
			{/if}
			<div class="mt-4 space-y-4">
				{#each info.fields as f (f.key)}
					{@const id = `ps-${info.id}-${f.key}`}
					{@const note = envNote(f)}
					{#if f.type === 'bool'}
						<label class="flex cursor-pointer items-start justify-between gap-4">
							<span class="min-w-0">
								<span class="block text-sm">{f.label}</span>
								{#if f.help}<span class="block text-xs text-subtle">{f.help}</span>{/if}
							</span>
							<input type="checkbox" class="peer sr-only" checked={values[f.key] === true}
								onchange={(e) => (values[f.key] = e.currentTarget.checked)} />
							<span aria-hidden="true"
								class="relative mt-0.5 h-5 w-9 shrink-0 rounded-full bg-surface-3 transition-colors peer-checked:bg-accent peer-focus-visible:outline-2 peer-focus-visible:outline-focus after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-fg after:transition-transform peer-checked:after:translate-x-4 peer-checked:after:bg-accent-fg"
							></span>
						</label>
					{:else}
						<div>
							<label class="block text-sm" for={id}>{f.label}{#if f.required}<span class="text-subtle"> (required)</span>{/if}</label>
							{#if f.type === 'choice'}
								<select {id} class="input mt-1 w-full" value={String(values[f.key] ?? '')}
									onchange={(e) => (values[f.key] = e.currentTarget.value)}>
									{#if !f.required}<option value="">Not set</option>{/if}
									{#each f.choices ?? [] as [v, text] (v)}<option value={v}>{text}</option>{/each}
								</select>
							{:else if f.type === 'password'}
								<div class="mt-1 flex gap-2">
									<input {id} type="password" class="input min-w-0 flex-1" autocomplete="off"
										placeholder={f.is_set ? 'Saved, type to replace' : f.placeholder || 'Not set'}
										disabled={clear[f.key]} bind:value={secrets[f.key]} />
									{#if f.is_set}
										<button type="button" class="btn-ghost text-xs" aria-pressed={!!clear[f.key]}
											onclick={() => (clear[f.key] = !clear[f.key])}>{clear[f.key] ? 'Keep' : 'Remove'}</button>
									{/if}
								</div>
							{:else}
								<input {id} type={f.type === 'number' ? 'number' : 'text'} class="input mt-1 w-full"
									placeholder={f.placeholder} value={values[f.key] ?? ''}
									oninput={(e) => (values[f.key] = e.currentTarget.value)} />
							{/if}
							{#if f.help}<p class="mt-1 text-xs text-subtle">{f.help}</p>{/if}
							{#if note}<p class="mt-1 text-xs text-subtle">{note}</p>{/if}
							{#if clear[f.key]}<p class="mt-1 text-xs text-danger">Removed when you save.</p>{/if}
						</div>
					{/if}
				{/each}
			</div>
			{#if testing.error}<div class="mt-4"><Notice kind="error">{testing.error}</Notice></div>{/if}
			{#if tested}<div class="mt-4" role="status"><Notice kind={tested.ok ? 'success' : 'error'}>{tested.message}</Notice></div>{/if}
			{#if save.error}<div class="mt-4"><Notice kind="error">{save.error}</Notice></div>{/if}
			{#if save.done && !pending}<div class="mt-4"><Notice kind="success">{save.done}</Notice></div>{/if}
		{/if}
		<div class="mt-5 flex flex-wrap items-center justify-end gap-2">
			{#if info}
				<button type="button" class="btn-outline mr-auto" disabled={testing.busy} onclick={runTest}
					title="Runs one real search{pending ? ' with the values typed above, without saving them' : ''}">
					{testing.busy ? 'Testing…' : 'Test connection'}</button>
			{/if}
			<button type="button" class="btn-ghost" onclick={() => (providerId = null)}>Close</button>
			{#if info}
				<button type="submit" class="btn-primary" disabled={!pending || save.busy}>
					{save.busy ? 'Saving…' : 'Save'}
				</button>
			{/if}
		</div>
	</form>
</dialog>
