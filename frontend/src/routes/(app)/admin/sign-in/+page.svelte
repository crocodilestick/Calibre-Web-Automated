<script lang="ts">
	import { untrack } from 'svelte';
	import SignInSection from '$lib/components/admin/SignInSection.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';

	let { data } = $props();
	const form = new ConfigForm(untrack(() => data.config));
	const proxyOff = $derived(!form.bool('features.reverse_proxy_login'));
</script>

<svelte:head><title>Sign-in · Admin</title></svelte:head>

<ConfigNotices {form} />
<SignInSection config={form.saved} onsaved={(r) => form.adopt(r)} />

<CwaSection {form} title="On the sign-in page" description="What people see there besides the login type above"
	keys={['features.remote_login', 'security.disable_standard_login']}>
	<div class="divide-y divide-line">
		<CwaToggle {form} key="features.remote_login" label="Sign in from another device" hint="Shows a code to approve on a phone or computer that is already signed in. Handy on e-readers, where typing a password is slow." />
		<CwaToggle {form} key="security.disable_standard_login" label="Hide username and password" hint="Everyone must use another way in. Make sure an administrator can sign in that way first, or you lock yourself out." />
	</div>
</CwaSection>

<CwaSection {form} title="Reverse proxy" description="Let a proxy such as Authelia, Authentik or Cloudflare Access sign people in"
	keys={['features.reverse_proxy_login', 'features.reverse_proxy_header_name', 'features.reverse_proxy_auto_create_users', 'features.reverse_proxy_access_team_domain', 'features.reverse_proxy_access_aud']}>
	<CwaToggle {form} key="features.reverse_proxy_login" label="Trust the proxy’s username header" hint="CWA signs in whoever the header names. Only turn this on if nobody can reach CWA without going through the proxy." />
	<div class="mt-3 max-w-sm">
		<ConfigText {form} key="features.reverse_proxy_header_name" label="Header name" placeholder="Remote-User" mono disabled={proxyOff} hint="The header your proxy puts the username in." />
	</div>
	<div class="mt-3">
		<CwaToggle {form} key="features.reverse_proxy_auto_create_users" label="Create accounts for new names" hint="Someone the proxy lets in who has no account here gets one, with the new user defaults." disabled={proxyOff} />
	</div>
	<h3 class="eyebrow mt-5 mb-1">Cloudflare Access</h3>
	<p class="mb-3 text-xs text-subtle">Fill in both to check Cloudflare’s signed token on every sign-in, so the header can’t be forged. Checked when you save.</p>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<ConfigText {form} key="features.reverse_proxy_access_team_domain" label="Team domain" placeholder="https://yourteam.cloudflareaccess.com" disabled={proxyOff} />
		<ConfigText {form} key="features.reverse_proxy_access_aud" label="Application AUD tag" mono disabled={proxyOff} hint="A wrong tag refuses every proxy sign-in, so keep an administrator with a local password." />
	</div>
</CwaSection>
