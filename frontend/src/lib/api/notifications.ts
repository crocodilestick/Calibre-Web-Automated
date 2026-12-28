// Notifications through Telegram, ntfy and Apprise (cps/api/notifications.py).
import { api } from './client';

type Opts = { fetch?: typeof fetch };
type TestResult = { ok: boolean; message: string };

/** When a list of new books goes out. day: 0 is Monday; hour is the server's time. */
export interface Digest {
	every: 'off' | 'day' | 'week';
	day: number;
	hour: number;
}

/** Which messages somebody gets. `events` lists the ones they can choose. */
export interface NotificationChoice {
	events: Record<string, boolean>;
	digest: Digest;
}

export interface NotificationText {
	event: string;
	/** What the text can hold, as {title}. */
	fields: string[];
	/** The admin wrote it; otherwise it is CWA's own. */
	own: boolean;
	title: string;
	body: string;
}

export interface NotificationAlert extends NotificationChoice {
	id: string;
	service: string;
	address: string;
}

export interface NotificationSettings {
	/** The bot's user name, null without a bot. */
	telegram_bot: string | null;
	ntfy_server: string | null;
	ntfy_token_set: boolean;
	alerts: NotificationAlert[];
	/** Where people open CWA, put in front of links. Empty: no links. */
	address: string;
	texts: NotificationText[];
}

export interface MyNotifications extends NotificationChoice {
	telegram_bot: string | null;
	telegram_linked: boolean;
	telegram_name: string | null;
	ntfy_server: string | null;
	ntfy_topic: string;
}

export const notifications = {
	settings: {
		get: (o: Opts = {}) => api.get<NotificationSettings>('/admin/notifications', undefined, o),
		save: (changes: { telegram_token?: string; ntfy_server?: string; ntfy_token?: string; address?: string }) =>
			api.patch<NotificationSettings>('/admin/notifications', changes),
		addAlert: (url: string) => api.post<NotificationSettings>('/admin/notifications/alerts', { url }),
		saveText: (event: string, text: { title: string; body: string }) =>
			api.put<NotificationSettings>(`/admin/notifications/texts/${event}`, text),
		resetText: (event: string) => api.delete<NotificationSettings>(`/admin/notifications/texts/${event}`),
		chooseAlert: (id: string, changes: Partial<NotificationChoice>) =>
			api.patch<NotificationSettings>(`/admin/notifications/alerts/${id}`, changes),
		removeAlert: (id: string) => api.delete<NotificationSettings>(`/admin/notifications/alerts/${id}`),
		testAlert: (id: string) => api.post<TestResult>(`/admin/notifications/alerts/${id}/test`, {})
	},
	mine: {
		get: () => api.get<MyNotifications>('/auth/me/notifications'),
		save: (ntfy_topic: string) => api.patch<MyNotifications>('/auth/me/notifications', { ntfy_topic }),
		choose: (changes: Partial<NotificationChoice>) => api.patch<MyNotifications>('/auth/me/notifications', changes),
		linkTelegram: () => api.post<{ url: string; minutes: number }>('/auth/me/notifications/telegram', {}),
		checkTelegram: () => api.post<MyNotifications>('/auth/me/notifications/telegram/check', {}),
		unlinkTelegram: () => api.delete<MyNotifications>('/auth/me/notifications/telegram'),
		test: () => api.post<TestResult>('/auth/me/notifications/test', {})
	}
};
