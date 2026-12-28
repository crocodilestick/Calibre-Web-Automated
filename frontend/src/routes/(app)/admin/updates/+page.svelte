<script lang="ts">
	import { base } from '$app/paths';
	import { copyText } from '$lib/clipboard';
	import { onMount, untrack } from 'svelte';
	import { ApiError } from '$api';
	import { admin, type UpdateStatus } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));
	let found = $state<UpdateStatus | null>(null);
	const u = $derived<UpdateStatus>(found ?? { updater_available: false });
	let checking = $state(false);
	let checkError = $state('');

	async function check(force: boolean) {
		checking = true;
		checkError = '';
		try {
			found = await admin.update.check({}, force);
		} catch (e) {
			checkError = e instanceof ApiError ? e.message : String(e);
		} finally {
			checking = false;
		}
	}

	onMount(() => void check(false));

	const image = $derived(u.image ?? 'crocodilestick/calibre-web-automated');
	const checked = $derived(u.checked_at ? new Date(u.checked_at * 1000).toLocaleString() : '');
	const verdict = $derived(
		{
			update_available: 'A newer version is available.',
			up_to_date: 'You are on the newest release.',
			ahead: 'This build is newer than the newest release (a development or pre-release build).',
			unknown_installed: 'This install has no release number (a source checkout or a custom build), so there is nothing to compare.',
			check_failed: 'Could not check for new releases.',
			checks_off: 'The daily check is off. Press Check again to look now.'
		}[u.state ?? 'check_failed']
	);

	const commands = $derived([
		{
			key: 'compose',
			label: 'Docker Compose',
			hint: 'In the folder with your docker-compose.yml',
			text: 'docker compose pull\ndocker compose up -d'
		},
		{
			key: 'run',
			label: 'docker run',
			hint: 'Pull, then remove and start the container again with the same options you used before',
			text: `docker pull ${image}:latest\ndocker stop calibre-web-automated\ndocker rm calibre-web-automated\ndocker run ... ${image}:latest`
		}
	]);

	let copied = $state<string | null>(null);
	async function copy(key: string, text: string, el: HTMLElement | undefined) {
		try {
			await copyText(text);
			copied = key;
			setTimeout(() => copied === key && (copied = null), 2000);
		} catch {
			// The clipboard API needs HTTPS; over plain HTTP select the text for Ctrl+C instead.
			if (el) {
				const range = document.createRange();
				range.selectNodeContents(el);
				getSelection()?.removeAllRanges();
				getSelection()?.addRange(range);
			}
		}
	}
	const blocks: Record<string, HTMLElement> = $state({});

	// Release notes start clipped; "See more" shows them whole.
	let expanded = $state<Record<string, boolean>>({});
	let clipped = $state<Record<string, boolean>>({});
	function overflowing(node: HTMLElement, report: (v: boolean) => void) {
		const measure = () => report(node.scrollHeight > node.clientHeight + 4);
		const ro = new ResizeObserver(measure);
		ro.observe(node);
		measure();
		return { destroy: () => ro.disconnect() };
	}

	const date = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString() : '');
</script>

<svelte:head><title>Updates · Admin</title></svelte:head>

<Section title="Version" description="CWA is updated by pulling a newer Docker image and recreating the container">
	{#snippet actions()}
		<button class="btn-outline" disabled={checking} onclick={() => check(true)}>{checking ? 'Checking…' : 'Check again'}</button>
	{/snippet}
	{#if u.updater_available}
		<pre class="overflow-auto rounded-md bg-bg p-3 text-xs text-muted">{JSON.stringify(u.status, null, 2)}</pre>
	{:else}
		{#if checkError}<Notice kind="error">{checkError}</Notice>{/if}
		{#if u.error}<Notice kind="error">{u.error}{u.latest_version ? '; showing the last result we have.' : '.'}</Notice>{/if}
		{#if found}
			<div class="flex flex-wrap items-end gap-10">
				<div>
					<p class="text-xs tracking-wider text-subtle uppercase">Installed</p>
					<p class="font-serif text-4xl">{u.current_version || 'unknown'}</p>
				</div>
				<div>
					<p class="text-xs tracking-wider text-subtle uppercase">Newest release</p>
					<p class="font-serif text-4xl {u.update_available ? 'text-accent' : ''}">{u.latest_version || 'unknown'}</p>
				</div>
			</div>
			<p class="mt-5 text-sm {u.update_available ? 'text-accent' : u.state === 'check_failed' ? 'text-danger' : 'text-muted'}">
				{verdict}
				{#if checked}<span class="text-subtle"> Checked {checked}.</span>{/if}
			</p>
		{/if}
	{/if}
	<p class="mt-2 text-sm text-subtle">Every release is free. <a class="text-accent hover:underline" href="{base}/admin/support">Ways to support the project</a></p>
</Section>

<CwaSection {form} title="Update notices" description="Hear about new releases without opening this tab" keys={['cwa_update_notifications']}>
	<CwaToggle {form} key="cwa_update_notifications" label="Check for new versions every day" hint="Tells admins when a new version is out. Checks are counted anonymously to estimate how many installs there are." />
</CwaSection>

{#if !u.updater_available}
	<Section title="How to update" description="Run these on the machine that hosts CWA. Your library, settings and users live in mounted folders and are kept.">
		<div class="space-y-5">
			{#each commands as c (c.key)}
				<div>
					<div class="mb-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-1">
						<p class="shrink-0 text-sm font-medium">{c.label}</p>
						<p class="text-xs text-subtle max-sm:order-last max-sm:basis-full sm:flex-1">{c.hint}</p>
						<button class="btn-outline ml-auto shrink-0 px-2.5 py-1 text-xs" onclick={() => copy(c.key, c.text, blocks[c.key])}>
							{copied === c.key ? 'Copied' : 'Copy'}
						</button>
					</div>
					<pre bind:this={blocks[c.key]} class="overflow-auto rounded-md bg-bg p-3 font-mono text-xs select-all">{c.text}</pre>
				</div>
			{/each}
			<ul class="list-disc space-y-1 pl-5 text-sm text-muted">
				<li>Using a fixed version tag such as <code class="font-mono text-xs">{image}:v4.0.8</code>? Change the tag to the new version first; pulling the same tag again changes nothing.</li>
				<li>Portainer, Komodo, Unraid and similar tools: use their pull and redeploy (or "recreate") action for this container.</li>
			</ul>
		</div>
	</Section>
{/if}

{#if !u.updater_available && u.update_available && u.releases?.length}
	<Section title="What's new" description="Every release since the installed one, newest first">
		{#snippet actions()}
			<a class="btn-outline" href={u.releases_url} target="_blank" rel="noopener noreferrer">All releases</a>
		{/snippet}
		<div class="space-y-3">
			{#each u.releases as r, i (r.version)}
				<details class="rounded-md border border-line/70 bg-surface-2" open={i === 0}>
					<summary class="flex cursor-pointer items-baseline gap-3 px-4 py-2.5">
						<span class="font-serif text-lg">{r.name}</span>
						{#if r.name !== r.version}<span class="font-mono text-xs text-subtle">{r.version}</span>{/if}
						<span class="ml-auto text-xs text-subtle">{date(r.published_at)}</span>
					</summary>
					<div class="border-t border-line/60 px-4 py-3">
						<div class="relative">
							<div
								class="release-notes overflow-hidden {expanded[r.version] ? '' : 'max-h-72'}"
								use:overflowing={(v) => (clipped[r.version] = v)}
							>
								{#if r.notes_html}{@html r.notes_html}{:else if r.notes}<p class="whitespace-pre-wrap">{r.notes}</p>{:else}<p>No release notes.</p>{/if}
							</div>
							{#if clipped[r.version] && !expanded[r.version]}
								<div class="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-surface-2 to-transparent"></div>
							{/if}
						</div>
						<div class="mt-3 flex flex-wrap gap-2">
							{#if clipped[r.version] || expanded[r.version]}
								<button class="btn-outline px-3 py-1 text-sm" onclick={() => (expanded[r.version] = !expanded[r.version])}>
									{expanded[r.version] ? 'See less' : 'See more'}
								</button>
							{/if}
							<a class="btn-outline px-3 py-1 text-sm" href={r.url} target="_blank" rel="noopener noreferrer">Open on GitHub</a>
						</div>
					</div>
				</details>
			{/each}
		</div>
	</Section>
{/if}
