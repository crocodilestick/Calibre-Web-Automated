<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { adminServer, type GmailSignIn, type MailChanges, type MailSettings, type SendTitlePreview } from '$lib/api/admin';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import CwaNumber from '$lib/components/admin/cwa/CwaNumber.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	const cwaForm = new CwaForm(untrack(() => data.settings));

	let mail = $state<MailSettings>(structuredClone(data.mail));
	let form = $state(fromSettings(data.mail));
	let saved = $state(fromSettings(data.mail));
	let password = $state('');

	function fromSettings(m: MailSettings) {
		return {
			server_type: m.server_type,
			server: m.server ?? '',
			port: m.port ?? 25,
			encryption: m.encryption ?? 0,
			login: m.login ?? '',
			from: m.from ?? '',
			max_size_mb: m.max_size_mb || 25
		};
	}
	const dirty = $derived(password !== '' || JSON.stringify(form) !== JSON.stringify(saved));

	function apply(m: MailSettings) {
		mail = m;
		form = fromSettings(m);
		saved = fromSettings(m);
		password = '';
		titleTemplate = m.send_title_template ?? '';
	}

	// Title on sent books (#285): its own section and save, so it never resubmits the server form.
	const TITLE_PRESETS = [
		{ label: 'Series - 03 - Title', template: '{series} - {series_index:02} - {title}' },
		{ label: 'Title (Series #3)', template: '{title} ({series} #{series_index})' },
		{ label: 'Series 3: Title', template: '{series} {series_index}: {title}' }
	];
	let titleTemplate = $state(data.mail.send_title_template ?? '');
	const titleDirty = $derived(titleTemplate.trim() !== (mail.send_title_template ?? ''));
	let preview = $state<SendTitlePreview | null>(null);
	let previewError = $state('');
	$effect(() => {
		const template = titleTemplate.trim();
		if (!template) {
			preview = null;
			previewError = '';
			return;
		}
		const timer = setTimeout(async () => {
			try {
				preview = await adminServer.mail.titlePreview(template);
				previewError = '';
			} catch (e) {
				preview = null;
				previewError = e instanceof Error ? e.message : String(e);
			}
		}, 300);
		return () => clearTimeout(timer);
	});
	const saveTitle = new Task();
	async function submitTitle(e: SubmitEvent) {
		e.preventDefault();
		const r = await saveTitle.run(
			() => adminServer.mail.update({ send_title_template: titleTemplate.trim() }),
			titleTemplate.trim() ? 'Title template saved.' : 'Sent books keep their own title.'
		);
		if (r) {
			mail = r;
			titleTemplate = r.send_title_template;
		}
	}

	const save = new Task();
	async function submit(e: SubmitEvent) {
		e.preventDefault();
		const body: MailChanges = { ...form, encryption: Number(form.encryption) as 0 | 1 | 2 };
		if (form.server_type === 'gmail') {
			// Gmail only uses the type and the size limit; leave the SMTP fields as stored.
			body.server = undefined;
			body.port = undefined;
			body.encryption = undefined;
			body.login = undefined;
			body.from = undefined;
		}
		if (password) body.password = password;
		const r = await save.run(() => adminServer.mail.update(body), 'Email settings saved.');
		if (r) apply(r);
	}

	const test = new Task();
	async function sendTest() {
		const r = await test.run(() => adminServer.mail.test());
		if (r) test.done = `Test email queued for ${r.recipient}. Check the Tasks page for the result.`;
	}

	const gmail = new Task();
	async function authorize() {
		const r = await gmail.run(() => adminServer.mail.gmailAuthorize());
		if (r?.consent_url) consentUrl = r.consent_url;
		else if (r) signedIn(r);
	}
	// A first sign-in: approve on Google's page, then paste the address it ends on.
	let consentUrl = $state('');
	let returned = $state('');
	async function finishSignIn(e: SubmitEvent) {
		e.preventDefault();
		const r = await gmail.run(() => adminServer.mail.gmailFinish(returned));
		if (r) signedIn(r);
	}
	function signedIn(r: GmailSignIn) {
		consentUrl = returned = '';
		apply(r.mail);
		gmail.done = r.email ? `Gmail signed in as ${r.email}.` : 'Gmail sign-in refreshed.';
	}
	let confirmRevoke = $state(false);
	async function revoke() {
		const r = await gmail.run(() => adminServer.mail.update({ revoke_gmail: true }), 'Gmail access revoked.');
		if (r) apply(r);
	}
</script>

<svelte:head><title>Email server · Admin</title></svelte:head>

<form onsubmit={submit}>
	<Section title="Email server" description="Used to send books to e-readers and for password resets">
		{#snippet actions()}
			<span class="chip {mail.configured ? 'border-success/60 text-success' : ''}">{mail.configured ? 'Configured' : 'Not configured'}</span>
			<button class="btn-primary" type="submit" disabled={!dirty || save.busy}>{save.busy ? 'Saving…' : 'Save'}</button>
		{/snippet}
		{#if save.error}<Notice kind="error">{save.error}</Notice>{/if}
		{#if save.done && !dirty}<Notice kind="success">{save.done}</Notice>{/if}

		<fieldset class="mb-4 flex flex-wrap gap-4 text-sm">
			<legend class="mb-2 text-sm text-muted">Send through<WikiHelp label="Send through" /></legend>
			<label class="flex items-center gap-2"><input type="radio" value="smtp" bind:group={form.server_type} /> SMTP server</label>
			<label class="flex items-center gap-2 has-[:disabled]:opacity-50">
				<input type="radio" value="gmail" bind:group={form.server_type} disabled={!mail.gmail_available} /> Gmail
				{#if !mail.gmail_available}<span class="text-xs text-subtle">(not available on this server)</span>{/if}
			</label>
		</fieldset>

		{#if form.server_type === 'smtp'}
			<div class="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
				<label class="text-sm">SMTP hostname<WikiHelp label="SMTP hostname" />
					<input class="input mt-1" bind:value={form.server} autocomplete="off" placeholder="smtp.example.com" />
				</label>
				<label class="text-sm">Port<WikiHelp label="Port" />
					<input class="input mt-1" type="number" min="1" max="65535" bind:value={form.port} />
				</label>
				<label class="text-sm">Encryption<WikiHelp label="Encryption" />
					<select class="input mt-1" bind:value={form.encryption}>
						<option value={0}>None</option>
						<option value={1}>STARTTLS</option>
						<option value={2}>SSL/TLS</option>
					</select>
				</label>
				<label class="text-sm">Login<WikiHelp label="Login" />
					<input class="input mt-1" bind:value={form.login} autocomplete="off" />
				</label>
				<label class="text-sm">Password<WikiHelp label="Password" />
					<input class="input mt-1" type="password" autocomplete="new-password" bind:value={password}
						placeholder={mail.password_set ? 'Stored; type to replace' : 'Not set'} />
				</label>
				<label class="text-sm">From address<WikiHelp label="From address" />
					<input class="input mt-1" bind:value={form.from} placeholder="Library <library@example.com>" />
				</label>
			</div>
		{/if}
		<label class="mt-3 block text-sm sm:max-w-xs">Attachment size limit (MB)<WikiHelp label="Attachment size limit (MB)" />
			<input class="input mt-1" type="number" min="1" bind:value={form.max_size_mb} />
		</label>
	</Section>
</form>

<CwaSection form={cwaForm} title="Automatic sends" description="New books go by themselves to everyone who turned on auto-send in their profile" keys={['auto_send_delay_minutes']}>
	<CwaNumber form={cwaForm} key="auto_send_delay_minutes" label="Wait before sending a new book" hint="Gives metadata fetching time to finish." />
</CwaSection>

<form onsubmit={submitTitle}>
	<Section title="Title on sent books" description="Rename books on their way to an e-reader, like Calibre's metadata plugboards">
		{#snippet actions()}
			<button class="btn-primary" type="submit" disabled={!titleDirty || saveTitle.busy || !!previewError}>
				{saveTitle.busy ? 'Saving…' : 'Save'}
			</button>
		{/snippet}
		{#if saveTitle.error}<Notice kind="error">{saveTitle.error}</Notice>{/if}
		{#if saveTitle.done && !titleDirty}<Notice kind="success">{saveTitle.done}</Notice>{/if}
		{#if !mail.ebook_meta_path && titleTemplate.trim()}
			<Notice kind="error">
				Calibre's <code>ebook-meta</code> wasn't found, so books are sent with their own title. See
				<a class="underline" href="{base}/admin/import/conversion">Import › Conversion</a>.
			</Notice>
		{/if}
		<label class="block text-sm">Title template<WikiHelp label="Title template" />
			<input class="input mt-1 font-mono" bind:value={titleTemplate} autocomplete="off" spellcheck="false"
				placeholder="Empty: send the book's own title" />
		</label>
		<div class="mt-2 flex flex-wrap items-center gap-2 text-xs" data-search="skip">
			<span class="text-subtle">Presets:</span>
			{#each TITLE_PRESETS as p (p.template)}
				<button type="button" class="chip hover:border-accent" onclick={() => (titleTemplate = p.template)}>{p.label}</button>
			{/each}
			{#if titleTemplate}
				<button type="button" class="chip hover:border-accent" onclick={() => (titleTemplate = '')}>Clear</button>
			{/if}
		</div>
		{#if previewError}
			<p class="mt-3 text-sm text-danger">{previewError}</p>
		{:else if preview && preview.samples.length}
			<ul class="mt-3 space-y-1 text-sm">
				{#each preview.samples as s (s.id)}
					<li><span class="text-subtle">{s.title} →</span> <span class="font-medium">{s.sent}</span></li>
				{/each}
			</ul>
		{/if}
		<p class="mt-3 text-sm text-muted">
			Fields: {#each mail.send_title_fields ?? [] as f, i (f)}<code>{'{' + f + '}'}</code>{i < (mail.send_title_fields?.length ?? 0) - 1 ? ', ' : ''}{/each}.
			<code>{'{series_index:02}'}</code> pads the number to two digits. Books without a series keep their plain
			title. The new title goes into the emailed copy and its file name; the book in your library is not changed.
		</p>
	</Section>
</form>

{#if form.server_type === 'gmail' || mail.server_type === 'gmail' || mail.gmail_authorized}
	<Section title="Gmail account" description="Send mail through a Google account with OAuth">
		{#snippet actions()}
			<button class="btn-outline" disabled={gmail.busy || !mail.gmail_available} onclick={authorize}>
				{gmail.busy ? 'Working…' : mail.gmail_authorized ? 'Refresh sign-in' : 'Sign in'}
			</button>
			{#if mail.gmail_authorized}
				<button class="btn-ghost" disabled={gmail.busy} onclick={() => (confirmRevoke = true)}>Revoke</button>
			{/if}
		{/snippet}
		{#if gmail.error}<Notice kind="error">{gmail.error}</Notice>{/if}
		{#if gmail.done}<Notice kind="success">{gmail.done}</Notice>{/if}
		<p class="text-sm">Status: {mail.gmail_authorized ? 'signed in' : 'not signed in'}</p>
		{#if consentUrl}
			<form class="mt-4 flex flex-col gap-4 text-sm" onsubmit={finishSignIn}>
				<ol class="list-decimal space-y-3 pl-5">
					<li>Open <a class="text-accent underline" href={consentUrl} target="_blank" rel="noopener noreferrer">Google's sign-in page</a> and allow what it asks for.</li>
					<li>You land on a page that doesn't load, with an address starting with <code>http://localhost</code>. That is expected. Copy the whole address.</li>
					<li>
						<label for="gmail-address" data-search="skip">Paste the address here</label>
						<div class="mt-2 flex flex-wrap gap-2">
							<input id="gmail-address" class="input min-w-0 flex-1 basis-64 font-mono" autocomplete="off" spellcheck="false" placeholder="http://localhost/?state=…" required bind:value={returned} />
							<button class="btn-primary" disabled={gmail.busy}>{gmail.busy ? 'Signing in…' : 'Finish sign-in'}</button>
						</div>
					</li>
				</ol>
			</form>
		{:else if !mail.gmail_authorized}
			<p class="mt-2 text-sm text-muted">
				Signing in needs a <code>gmail.json</code> in the config folder: the OAuth client of a Google Cloud project, type “Desktop app”, with the Gmail API turned on.
			</p>
		{/if}
	</Section>
{/if}

<Section title="Test" description="Queue a test email to your own address with the saved settings">
	{#snippet actions()}
		<button class="btn-outline" disabled={test.busy || dirty || !mail.configured} onclick={sendTest}>{test.busy ? 'Sending…' : 'Send test email'}</button>
	{/snippet}
	{#if dirty}<p class="text-sm text-subtle">Save your changes first.</p>{:else if !mail.configured}<p class="text-sm text-subtle">Configure a server first.</p>{/if}
	{#if test.error}<Notice kind="error">{test.error}</Notice>{/if}
	{#if test.done}<Notice kind="success">{test.done}</Notice>{/if}
</Section>

<ConfirmDialog bind:open={confirmRevoke} title="Revoke Gmail access?" confirmLabel="Revoke" danger onconfirm={revoke}>
	The stored Google token is deleted. Sending through Gmail stops until you sign in again.
</ConfirmDialog>
