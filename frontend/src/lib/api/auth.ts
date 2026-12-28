import { api, resetCsrf, type RequestOptions } from './client';
import type { AuthConfig, AuthNotice, KoboTokenInfo, KoboTokenStatus, ProfileChanges, User, UserProfile } from './types';
import type { AuthMessage, RegisterRequest, RemoteLoginStart, RemoteLoginStatus } from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

export const auth = {
	/** Login options. `auto` asks for auto_login_url (CWA_OAUTH_AUTO_LOGIN_HOSTS); only the login page asks. */
	config: (opts?: Opts, auto = false) =>
		api.get<AuthConfig>('/auth/config', auto ? { auto: 1 } : undefined, opts),
	/** Messages the server queued for the login page (a failed OAuth login), handed out once. */
	notices: (opts?: Opts) =>
		api.get<{ notices: AuthNotice[] }>('/auth/notices', undefined, opts).then((r) => r.notices),
	/** The current user; 401 ApiError when nobody is logged in and anonymous browsing is off. */
	me: (opts?: Opts) => api.get<User>('/auth/me', undefined, opts),
	/** The current user's editable profile plus the locale / book-language choices; 403 for Guest. */
	profile: (opts?: Opts) => api.get<UserProfile>('/auth/me/profile', undefined, opts),
	/** Change the current user's own profile or password; returns the updated profile. */
	updateProfile: (changes: ProfileChanges) => api.patch<UserProfile>('/auth/me', changes),
	/** Whether Kobo sync is on and the user has a token (never the token itself). */
	koboToken: (opts?: Opts) => api.get<KoboTokenStatus>('/auth/me/kobo-token', undefined, opts),
	/** Create the Kobo token if missing and return it with the device api_endpoint URL. */
	createKoboToken: () => api.post<KoboTokenInfo>('/auth/me/kobo-token'),
	deleteKoboToken: () => api.delete<KoboTokenStatus>('/auth/me/kobo-token'),
	/** Forget what was synced so the next Kobo sync sends everything again. */
	koboFullSync: () => api.post<{ deleted: number }>('/auth/me/kobo-full-sync'),
	/** Unlink an OAuth provider (linking goes through the provider's link_url). */
	unlinkOAuth: (providerId: string) =>
		api.delete<UserProfile>(`/auth/me/oauth/${encodeURIComponent(providerId)}`),
	async login(username: string, password: string, remember = false): Promise<User> {
		const user = await api.post<User>('/auth/login', { username, password, remember });
		resetCsrf(); // the session was replaced
		return user;
	},
	async logout(): Promise<void> {
		await api.post<void>('/auth/logout');
		resetCsrf();
	},
	/** Self-registration; the generated password is emailed. Only when `config.registration`. */
	register: (body: RegisterRequest) => api.post<AuthMessage>('/auth/register', body),
	/** Reset a user's password to a random one and email it. */
	forgotPassword: (username: string) => api.post<AuthMessage>('/auth/forgot', { username }),
	remote: {
		/** Create a token for this browser to wait on while another device approves it. */
		start: () => api.post<RemoteLoginStart>('/auth/remote/start'),
		/** Poll a token; `verified` means this session is now logged in. */
		async status(token: string, opts?: Opts): Promise<RemoteLoginStatus> {
			const result = await api.get<RemoteLoginStatus>('/auth/remote/status', { token }, opts);
			if (result.status === 'verified') resetCsrf(); // the session was replaced
			return result;
		},
		/** The logged-in user approves a token shown on another device. */
		verify: (token: string) => api.post<{ status: 'verified' }>('/auth/remote/verify', { token })
	}
};
