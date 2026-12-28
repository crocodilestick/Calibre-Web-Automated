# The update check

`updates.calibre-web-automated.org`, a Cloudflare Worker of its own beside the website.
CWA asks it once a day for the newest version (`cps/cwa_release.py`), and it adds one to that day's total.

It keeps a date and a number per day. No IP addresses, no IDs, no request logs. Keep it that way: the wiki
(Settings → Updates) promises it.

## Read the totals

Open `https://updates.calibre-web-automated.org/counts`: any user name, the password is the secret `COUNTS_PASSWORD`.
A day's total is roughly the installs that were running that day with the check turned on. Days are UTC.

## Work on it

```sh
cd website && npm ci && cd update-check
echo 'COUNTS_PASSWORD=test' > .dev.vars      # not committed
npx wrangler dev                             # http://localhost:8787
curl -A Calibre-Web-Automated localhost:8787/latest
npx wrangler deploy
npx wrangler secret put COUNTS_PASSWORD
```

Cloudflare's free plan stops at 100,000 Worker requests a day for the whole account. Past that, or when this is
down, CWA asks GitHub instead and the check isn't counted.
