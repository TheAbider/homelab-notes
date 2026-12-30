// A Cloudflare Worker that watches a house from outside and writes to a Telegram group. It runs every 5 minutes (cron
// trigger `*/5 * * * *`). It says when one of your public pages goes down and when it's back.
//
// It's also the far end of a dead man's switch. Each sender in BEATS checks in with a POST to /beat/<its name> and a key
// of its own (`Authorization: Bearer <key>`). The group hears when one has been quiet for too long, and when it's back.
// The answer to a check-in says whether this Worker still runs on time and whether it can still write to Telegram, so
// the senders watch the Worker as well. A sender can say whether it can write to Telegram itself (`tg=ok` or
// `tg=failing since ...`): if it can't, its own alarms would reach nobody. Everything else gets a 404.
//
// When every page is down at once the message rings and mentions you. Everything else arrives without a sound.
//
// Before you work on the house, a sender can say so with its check-in: quiet=<when you'll be done, in epoch seconds, or
// 0>. Until then a dark house is said without a sound. If it's still dark afterwards, that rings, once.
//
// What it needs: the secrets TG_TOKEN and TG_CHAT, BEAT_KEYS (JSON: each sender's name and the SHA-256 of its key, in
// hex), if you like TG_PING (your Telegram user ID, for the mention), and a KV namespace bound as STATE. See README.md.

// ---- Yours: change these two lists. ----
const CHECKS = [
  { name: 'Cloud', url: 'https://cloud.example.com/status.php' },
  { name: 'Video', url: 'https://video.example.com/identity' },
  { name: 'Wiki', url: 'https://wiki.example.com/' },
  { name: 'Photos', url: 'https://photos.example.com/' },
  { name: 'Office', url: 'https://office.example.com/healthcheck' },
];
// Who checks in, and for how many minutes each may stay quiet before the group hears of it.
const BEATS = [
  { name: 'vps-east', what: 'a small server outside, east', late: 40 },
  { name: 'vps-west', what: 'a small server outside, west', late: 40 },
  { name: 'grafana', what: "the house's Grafana with its alert rules", late: 45 },
];
// ----
const TIMEOUT_MS = 15000;
const RETRY_WAIT_MS = 10000;
const RETRIES = 2;
const MINUTE = 60000;
// A message gets longer to be answered, and one try: Telegram may have taken it and only say so too late. One of mine
// arrived five times.
const SEND_TIMEOUT_MS = MINUTE;
// No new message once a run is this old: the next run starts 5 minutes after it and would send the same ones.
const SEND_UNTIL_MS = 3 * MINUTE;
// The free plan allows 1,000 KV writes a day: a sender's check-in is stored at most this often, and so is the
// schedule's own mark, `cron-at`.
const STORE_EVERY_MS = 10 * MINUTE;
// A planned window lasts two hours at most, with a few minutes' slack for the clocks.
const QUIET_MAX_MS = 125 * MINUTE;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function checkOnce(c) {
  const start = Date.now();
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const resp = await fetch(c.url, {
      method: 'HEAD',
      redirect: 'manual',
      signal: ctl.signal,
      headers: { 'User-Agent': 'outside-watcher' },
    });
    return { up: resp.status < 500, why: `HTTP ${resp.status}`, ms: Date.now() - start };
  } catch (e) {
    return { up: false, why: e.name === 'AbortError' ? 'timeout' : String(e.message || e), ms: Date.now() - start };
  } finally {
    clearTimeout(timer);
  }
}

// A service counts as down only if it fails three times, 10 seconds apart.
async function check(c) {
  let r = await checkOnce(c);
  for (let i = 0; i < RETRIES && !r.up; i++) {
    await sleep(RETRY_WAIT_MS);
    r = await checkOnce(c);
  }
  return { name: c.name, url: c.url, ...r };
}

const escapeHtml = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const utc = (ms) => `${new Date(ms).toISOString().slice(0, 16).replace('T', ' ')} UTC`;
const ago = (ms) => {
  const m = Math.floor(ms / MINUTE);
  return m < 120 ? `${m} minutes` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`;
};

// One call to the Bot API, tried three times when Telegram or the network fails: 10 seconds apart, or as long as a 429
// asks (retry_after, at most a minute). Not when Telegram refuses: a wrong token or a bot outside the group does not
// get better. Nor a message that was not answered in time: it may well be there. Returns '' when it worked, else why
// not, without the token.
async function telegram(env, method, body) {
  const posts = method === 'sendMessage';
  let why = '';
  let wait = RETRY_WAIT_MS;
  for (let i = 0; i <= RETRIES; i++) {
    if (i) await sleep(wait);
    wait = RETRY_WAIT_MS;
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), posts ? SEND_TIMEOUT_MS : TIMEOUT_MS);
    try {
      const resp = await fetch(`https://api.telegram.org/bot${env.TG_TOKEN}/${method}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctl.signal,
      });
      if (resp.ok) return '';
      why = `HTTP ${resp.status}`;
      if (resp.status === 429) {
        const asked = Number(((await resp.json().catch(() => ({}))).parameters || {}).retry_after);
        if (asked > 0) wait = Math.min(asked, 60) * 1000;
      } else if (resp.status < 500) break;
    } catch (e) {
      why = e.name === 'AbortError' ? 'timeout' : String(e.message || e);
      if (posts && why === 'timeout') break;
    } finally {
      clearTimeout(timer);
    }
  }
  why = why.split(String(env.TG_TOKEN)).join('<token>').replace(/\s+/g, ' ').slice(0, 120);
  console.log(`telegram ${method}: ${why}`);
  return why;
}

// Only ever to TG_CHAT.
async function send(env, text, urgent = false) {
  const body = { chat_id: env.TG_CHAT, text, disable_web_page_preview: true };
  if (!urgent) body.disable_notification = true;   // routine: arrives without a sound; only urgent messages ring
  if (urgent) {
    const who = env.TG_PING ? `<a href="tg://user?id=${env.TG_PING}">Urgent</a>` : 'Urgent';
    body.text = `🚨 ${who}: ${escapeHtml(text)}`;
    body.parse_mode = 'HTML';
  }
  return telegram(env, 'sendMessage', body);
}

const parse = (s, fallback) => {
  try {
    const v = JSON.parse(s);
    return v && typeof v === 'object' ? v : fallback;
  } catch (e) {
    return fallback;
  }
};

const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');

// The sender's key, checked against the SHA-256 that BEAT_KEYS holds for that name. Comparing digests leaks nothing
// useful through timing, and the secret never holds a usable key.
async function keyOk(env, name, auth) {
  const m = /^Bearer ([A-Za-z0-9_-]{32,128})$/.exec(auth || '');
  const want = String(parse(env.BEAT_KEYS, {})[name] || '').toLowerCase();
  if (!m || !/^[0-9a-f]{64}$/.test(want)) return false;
  const got = hex(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(m[1])));
  let diff = 0;
  for (let i = 0; i < 64; i++) diff |= got.charCodeAt(i) ^ want.charCodeAt(i);
  return diff === 0;
}

const notFound = () => new Response('Not found', { status: 404 });

// What a sender's check-in says of its own path to Telegram: 'ok', or 'failing since <UTC minute> UTC: <why>' in plain
// printable text and short; anything else says nothing (null).
const ownTelegram = (v) => (v === 'ok' || /^failing since \d{4}-\d\d-\d\d \d\d:\d\d UTC: [\x20-\x7e]{1,80}$/.test(v || '')
  ? v : null);
const failing = (v) => String(v || '').startsWith('failing');
// A planned window's end as a sender's check-in says it: epoch seconds, at most QUIET_MAX_MS on, or 0 for none; anything
// else says nothing (null).
const quietEnd = (v, now) => {
  if (!/^\d{1,12}$/.test(v || '')) return null;
  const sec = Number(v);
  return sec === 0 || (sec * 1000 > now && sec * 1000 <= now + QUIET_MAX_MS) ? sec : null;
};

export default {
  async scheduled(event, env, ctx) {
    const now = Date.now();
    let tg = null;   // this run's verdict on Telegram: null not tried, '' worked, else why not
    const note = (why) => { tg = tg || why; };

    // Announce the lists whenever they change, so every deploy proves the path to Telegram once. `added` keeps when
    // each sender was first expected: one that has never checked in is reported once its limit has passed from then.
    const names = CHECKS.map((c) => c.name).join(', ');
    const beatNames = BEATS.map((b) => b.name).join(', ');
    const listed = `${names}; check-ins from ${beatNames}`;
    const lists = parse(await env.STATE.get('checks'), {});
    const known = lists.added && typeof lists.added === 'object' ? lists.added : {};
    const added = Object.fromEntries(BEATS.map((b) => [b.name, Number(known[b.name]) || now]));
    const announce = lists.listed !== listed || BEATS.some((b) => !Number(known[b.name]));

    const results = await Promise.all(CHECKS.map(check));
    const prev = parse(await env.STATE.get('service-state'), {});
    const wasLate = (b) => String(prev[`beat:${b.name}`] || '').startsWith('late');
    const lateSince = (b) => Number(String(prev[`beat:${b.name}`] || '').slice(5)) || 0;
    const beats = await Promise.all(BEATS.map(async (b) => {
      const last = Number(await env.STATE.get(`beat:${b.name}`)) || 0;
      const base = last || added[b.name];
      // Once late, a sender stays late until it really checks in again: a fresh `added` time or a raised limit never
      // brings it back by itself.
      const late = now - base > b.late * MINUTE || (wasLate(b) && !(last > lateSince(b)));
      return { ...b, last, base, quiet: now - base, late };
    }));
    const state = Object.fromEntries(results.map((r) => [r.name, r.up ? 'up' : 'down']));
    for (const b of beats) {
      const key = `beat:${b.name}`;
      state[key] = !b.late ? 'ok' : wasLate(b) ? prev[key] : `late ${b.base}`;   // keeps when it went quiet
    }
    // Each sender's own path to Telegram, as its last check-in said: kept in the state only while it fails.
    const own = await Promise.all(BEATS.map(async (b) => ({ b, v: (await env.STATE.get(`tg:${b.name}`)) || 'ok' })));
    for (const o of own) if (failing(o.v)) state[`tg:${o.b.name}`] = o.v;
    const ownBad = own.filter((o) => failing(o.v) && !failing(prev[`tg:${o.b.name}`]));
    const ownBack = own.filter((o) => !failing(o.v) && failing(prev[`tg:${o.b.name}`]));

    const wentDown = results.filter((r) => !r.up && prev[r.name] !== 'down');
    const cameBack = results.filter((r) => r.up && prev[r.name] === 'down');
    const allDown = results.every((r) => !r.up);
    // A planned window, as the check-ins last said it: the latest end still to come. Everything going down inside
    // it is said without a sound; if the window ends with everything still down, that rings once. state.dark is
    // 'quiet <end>' while the dark house was said quietly, 'rang' once it rang.
    const ends = await Promise.all(BEATS.map(async (b) => (Number(await env.STATE.get(`quiet:${b.name}`)) || 0) * 1000));
    const quietUntil = Math.max(0, ...ends.filter((ms) => ms > now && ms <= now + QUIET_MAX_MS));
    const wasDark = String(prev.dark || '');
    let ringAfter = 0;
    if (allDown) {
      if (!wasDark) state.dark = wentDown.length && quietUntil ? `quiet ${quietUntil}` : 'rang';
      else if (wasDark.startsWith('quiet ') && !quietUntil) {
        state.dark = 'rang';
        ringAfter = Number(wasDark.slice(6)) || now;
      } else state.dark = wasDark.startsWith('quiet ') ? `quiet ${quietUntil}` : wasDark;
    }
    const wentQuiet = beats.filter((b) => b.late && !wasLate(b));
    const checksBack = beats.filter((b) => !b.late && wasLate(b));

    // This run's messages, before anything is written or sent.
    const outbox = [];
    if (announce) {
      outbox.push({ text: `Outside watcher: now checking ${names} every 5 minutes, and expecting check-ins from ${beatNames}.` });
    }
    if (wentDown.length) {
      const lines = wentDown.map((r) => `${r.name} is down (${r.why}), ${r.url}`);
      const hint = allDown ? '\nEverything is down: probably power, internet, the host or the server.' : '';
      const mark = allDown && quietUntil ? `Planned window until ${utc(quietUntil)}: ` : '';
      outbox.push({ text: `Outside watcher: ${mark}${lines.join('\n')}${hint}`, urgent: allDown && !quietUntil });
    }
    if (ringAfter) {
      outbox.push({ text: `Outside watcher: everything is still down after the planned window ended at ${utc(ringAfter)}: `
        + `${results.map((r) => `${r.name} (${r.why})`).join(', ')}. Probably power, internet, the host or the server.`, urgent: true });
    }
    if (cameBack.length) {
      outbox.push({ text: `Outside watcher: back up: ${cameBack.map((r) => `${r.name} (${r.ms} ms)`).join(', ')}` });
    }
    if (wentQuiet.length) {
      const lines = wentQuiet.map((b) => `no check-in from ${b.name} (${b.what}) for ${ago(b.quiet)}, `
        + (b.last ? `the last at ${utc(b.last)}` : `none since it was added at ${utc(b.base)}`));
      const hint = beats.length > 1 && beats.every((b) => b.late)
        ? '\nNone of them checks in: if they are up, look at beat.example.com and the BEAT_KEYS secret.' : '';
      outbox.push({ text: `Outside watcher: ${lines.join('\n')}${hint}` });
    }
    if (checksBack.length) {
      outbox.push({ text: `Outside watcher: check-ins again from ${checksBack
        .map((b) => `${b.name} (quiet since ${lateSince(b) ? utc(lateSince(b)) : 'an unknown time'})`).join(', ')}` });
    }
    if (ownBad.length) {
      outbox.push({ text: `Outside watcher: ${ownBad.map((o) => `${o.b.name} cannot post to Telegram itself (${o.v}), so `
        + 'its own alarms would reach nobody').join('\n')}` });
    }
    if (ownBack.length) {
      outbox.push({ text: `Outside watcher: ${ownBack.map((o) => o.b.name).join(', ')} can post to Telegram itself again` });
    }

    // Everything is written before anything is sent: when KV refuses a write, the run stops here and its messages
    // go out on the first run that can record them, instead of being sent again every 5 minutes. The lists go first,
    // so a refused state write after them still leaves this run's changes to be found again.
    if (announce) await env.STATE.put('checks', JSON.stringify({ listed, added }));
    if (JSON.stringify(state) !== JSON.stringify(prev)) {
      await env.STATE.put('service-state', JSON.stringify(state));
    }

    // What Telegram did not take before goes first, marked as delayed; a delayed dark-house message rings only while
    // the house is still dark. After a failure the rest of this run's messages wait for the next run (every try
    // costs subrequests, of which a free run has 50). At most the 10 newest wait. A message that was not answered in
    // time goes out once more, marked as perhaps a repeat, and then no more unless the house is dark; only a second
    // one in a row says that Telegram is failing.
    const pending = parse(await env.STATE.get('unsent'), []);
    const waiting = Array.isArray(pending) ? pending.filter((p) => p && typeof p.text === 'string') : [];
    const unsent = [];
    let refused = false;
    for (const p of waiting) {
      if (!refused && Date.now() - now < SEND_UNTIL_MS) {
        const mark = p.maybe ? 'may be a repeat' : 'delayed';
        const why = await send(env, `(${mark} from ${utc(Number(p.at) || now)}) ${p.text}`, Boolean(p.urgent) && allDown);
        if (why !== 'timeout' || p.maybe) note(why);
        if (!why) continue;
        refused = true;
        if (why === 'timeout') {
          if (!p.maybe || (p.urgent && allDown)) unsent.push({ ...p, maybe: true });
          continue;
        }
      }
      unsent.push(p);
    }
    for (const msg of outbox) {
      const p = { ...msg, at: now };
      if (!refused && Date.now() - now < SEND_UNTIL_MS) {
        const why = await send(env, msg.text, Boolean(msg.urgent));
        if (why !== 'timeout') note(why);
        if (!why) continue;
        refused = true;
        if (why === 'timeout') p.maybe = true;
      }
      unsent.push(p);
    }
    const keep = unsent.slice(-10);
    if (JSON.stringify(keep) !== JSON.stringify(waiting)) await env.STATE.put('unsent', JSON.stringify(keep));
    // Once an hour, on a run that sent nothing, ask Telegram whether the bot still reaches the group.
    if (tg === null && new Date(event.scheduledTime || now).getUTCMinutes() < 5) {
      note(await telegram(env, 'getChat', { chat_id: env.TG_CHAT }));
    }
    if (tg !== null) {
      const was = (await env.STATE.get('telegram')) || 'ok';
      if ((tg !== '') !== (was !== 'ok')) {
        await env.STATE.put('telegram', tg ? `failing since ${utc(now)}: ${tg}` : 'ok');
      }
    }
    // The run's own mark, read back by every check-in: the senders say so when it stops moving. A minute's slack
    // makes it move every 10 minutes, not every 15, since the runs are 5 minutes apart give or take a second.
    if (now - (Number(await env.STATE.get('cron-at')) || 0) >= STORE_EVERY_MS - MINUTE) {
      await env.STATE.put('cron-at', String(now));
    }
  },

  // Only a sender's check-in gets an answer: a POST to /beat/<name> with that sender's key. Anything else is a 404.
  async fetch(request, env) {
    const url = new URL(request.url);
    const m = /^\/beat\/([a-z0-9-]{1,63})$/.exec(url.pathname);
    const b = m && BEATS.find((x) => x.name === m[1]);
    // https only: a sender set up with http:// would have sent its key in clear, so it gets the 404 as well
    if (url.protocol !== 'https:' || request.method !== 'POST' || !b
        || !(await keyOk(env, b.name, request.headers.get('Authorization')))) {
      return notFound();
    }
    const now = Date.now();
    // A JSON check-in is Grafana's webhook: a sign of life only while its watchdog fires. Grafana also posts "resolved"
    // when the rule is paused, edited or deleted or its query fails, and DatasourceError or DatasourceNoData alerts
    // if the rule's error handling were ever changed from OK.
    let alive = true;
    let own = null;   // the sender's own path to Telegram, as it says it (a form field), else null
    let quietSaid = null;   // a planned window, as the sender says it (a form field), else null
    const type = request.headers.get('Content-Type') || '';
    if (type.includes('json')) {
      const alerts = parse(await request.text(), {}).alerts;
      alive = Array.isArray(alerts) && alerts.some((a) => a && a.status === 'firing' && a.labels
        && a.labels.watchdog === 'true' && !/^Datasource/.test(String(a.labels.alertname || '')));
    } else if (type.includes('x-www-form-urlencoded')) {
      const form = new URLSearchParams((await request.text()).slice(0, 1000));
      own = ownTelegram(form.get('tg'));
      quietSaid = quietEnd(form.get('quiet'), now);
    }
    // Written only when it changes: the free plan's KV writes are few. A refused write is tried again next time.
    if (own !== null && own !== ((await env.STATE.get(`tg:${b.name}`)) || 'ok')) {
      try {
        await env.STATE.put(`tg:${b.name}`, own);
      } catch (e) {
        console.log(`KV refused the Telegram state of ${b.name}: ${e.message}`);
      }
    }
    if (quietSaid !== null && String(quietSaid) !== ((await env.STATE.get(`quiet:${b.name}`)) || '0')) {
      try {
        await env.STATE.put(`quiet:${b.name}`, String(quietSaid));
      } catch (e) {
        console.log(`KV refused the planned window of ${b.name}: ${e.message}`);
      }
    }
    let stored = false;
    if (alive && now - (Number(await env.STATE.get(`beat:${b.name}`)) || 0) >= STORE_EVERY_MS) {
      try {
        await env.STATE.put(`beat:${b.name}`, String(now));
        stored = true;
      } catch (e) {
        // KV refusing writes (the daily limit, an outage): still answer, so the sender reads the schedule's mark,
        // which stops moving for the same reason, and reports that rather than a check-in it could not make.
        console.log(`KV refused the check-in of ${b.name}: ${e.message}`);
      }
    }
    const cronAt = Number(await env.STATE.get('cron-at')) || 0;
    const lines = ['ok', `stored=${stored ? 1 : 0}`,
      `cron_age_s=${cronAt ? Math.max(0, Math.round((now - cronAt) / 1000)) : -1}`,
      `telegram=${(await env.STATE.get('telegram')) || 'ok'}`,
      `quiet_until=${(await env.STATE.get(`quiet:${b.name}`)) || '0'}`];
    return new Response(`${lines.join('\n')}\n`, {
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' },
    });
  },
};
