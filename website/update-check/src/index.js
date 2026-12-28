// Answers the daily update check of CWA installs and counts them.
//
//   GET /latest   {"version": "v5.0.0"}; a request from CWA adds one to today's total
//   GET /counts   the totals, for the maintainer (Basic auth, any user name, secret COUNTS_PASSWORD)
//   anything else goes to the wiki section that explains the check
//
// The totals are one row per day: a date and a number. Nothing else about a request is read or kept.
import { DurableObject } from 'cloudflare:workers';

const REPO = 'https://github.com/crocodilestick/Calibre-Web-Automated';
const ABOUT = 'https://calibre-web-automated.org/docs/settings/updates/#what-the-daily-check-sends';
const KEEP_MS = 10 * 60 * 1000;
const VERSION = /^v?\d+\.\d+\.\d+([-.][0-9A-Za-z.-]+)?$/i;

export class Counter extends DurableObject {
	constructor(ctx, env) {
		super(ctx, env);
		ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY, checks INTEGER NOT NULL) WITHOUT ROWID');
	}
	add(day) {
		this.ctx.storage.sql.exec('INSERT INTO days VALUES (?, 1) ON CONFLICT (day) DO UPDATE SET checks = checks + 1', day);
	}
	days() {
		return this.ctx.storage.sql.exec('SELECT day, checks FROM days ORDER BY day DESC').toArray();
	}
}

let newest = { version: '', at: 0 };

/** The newest release that is neither a draft nor a pre-release. GitHub's page redirects to it, without
 *  the API's hourly limit, which Workers share with strangers on the same address. */
async function latest() {
	if (newest.version && Date.now() - newest.at < KEEP_MS) return newest.version;
	try {
		const answer = await fetch(`${REPO}/releases/latest`, { method: 'HEAD', redirect: 'manual', signal: AbortSignal.timeout(2500) });
		const version = decodeURIComponent((answer.headers.get('Location') ?? '').split('/releases/tag/')[1] ?? '');
		if (VERSION.test(version)) newest = { version, at: Date.now() };
	} catch {
		// keep the last answer; CWA asks GitHub itself when there is none
	}
	return newest.version;
}

async function allowed(request, password) {
	if (!password) return false;
	let given = '';
	try {
		given = atob((request.headers.get('Authorization') ?? '').replace(/^Basic /, '')).split(':').slice(1).join(':');
	} catch {
		return false;
	}
	const [a, b] = await Promise.all([given, password].map((s) => crypto.subtle.digest('SHA-256', new TextEncoder().encode(s))));
	return crypto.subtle.timingSafeEqual(a, b);
}

export default {
	async fetch(request, env, ctx) {
		const { pathname } = new URL(request.url);
		const headers = { 'Cache-Control': 'no-store' };
		const counter = () => env.COUNTER.get(env.COUNTER.idFromName('all'));

		if (pathname === '/latest' && request.method === 'GET') {
			if (request.headers.get('User-Agent')?.startsWith('Calibre-Web-Automated')) {
				const day = new Date().toISOString().slice(0, 10);
				// A counter that fails must not cost anybody their answer
				ctx.waitUntil(counter().add(day).catch((e) => console.error('count failed', e)));
			}
			const version = await latest();
			return version ? Response.json({ version }, { headers }) : Response.json({ error: 'unknown' }, { status: 503, headers });
		}
		if (pathname === '/counts') {
			if (!(await allowed(request, env.COUNTS_PASSWORD))) {
				return new Response('Password needed\n', { status: 401, headers: { ...headers, 'WWW-Authenticate': 'Basic realm="CWA counts"' } });
			}
			const days = await counter().days();
			return new Response(['day (UTC)   checks', ...days.map((d) => `${d.day}  ${d.checks}`)].join('\n') + '\n', { headers });
		}
		return Response.redirect(ABOUT, 302);
	},
};
