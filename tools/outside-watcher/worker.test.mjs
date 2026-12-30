// Behaviour test for worker.js, with fetch, KV, timers and the clock mocked. Run:
//   node worker.test.mjs [worker.js]
// The optional argument is another copy of the Worker to test (worker.mutants.py passes broken ones).
// One line per check, "ok   <name>" or "FAIL <name>"; exits 1 when any fails. Nothing leaves this process.
import { createHash } from 'node:crypto';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const realSetTimeout = globalThis.setTimeout;
const waits = [];   // every delay the Worker asked for
globalThis.setTimeout = (fn, ms) => { waits.push(ms); return realSetTimeout(fn, 0); };   // no real 10 s waits
let clock = 0;
Date.now = () => clock;

const target = process.argv[2] ? pathToFileURL(resolve(process.argv[2])).href
  : new URL('./worker.js', import.meta.url).href;
const mod = (await import(target)).default;

let failed = 0;
const ok = (name, cond) => {
  let good = false;
  let detail = '';
  try {
    good = Boolean(typeof cond === 'function' ? cond() : cond);
  } catch (e) {
    detail = `     (error: ${e.name}: ${e.message})`;
  }
  if (!good) failed++;
  console.log(`${good ? 'ok   ' : 'FAIL '}${name}`);   // the name alone: the mutation runner matches it exactly
  if (detail) console.log(detail);
};

const at = (h, m, day = 3) => Date.UTC(2026, 9, day, h, m);
const MIN = 60000;
const sha = (s) => createHash('sha256').update(s).digest('hex');
const EAST = 'eastKey_0123456789abcdefghijklmnopqrstuvwx';
const WEST = 'westKey_0123456789abcdefghijklmnopqrstuvwx';
const GRAF = 'grafKey_0123456789abcdefghijklmnopqrstuvwx';
const STRANGER = 'strangerKey_0123456789abcdefghijklmnopqrs';
const TOKEN = 'TOKEN123:fake';

let status = {};            // url -> status code, 'timeout' or 'weird'
let tgReply = [];           // Telegram's next answers: HTTP codes, or 'throw'; empty means 200
const tgAll = [];           // every Telegram call of the whole test
let tgCalls = [];           // the calls of the current run
globalThis.fetch = async (url, opts = {}) => {
  const u = String(url);
  if (u.startsWith('https://api.telegram.org/')) {
    const call = { method: u.split('/').pop(), body: JSON.parse(opts.body), url: u };
    tgAll.push(call);
    tgCalls.push(call);
    const r = tgReply.length ? tgReply.shift() : 200;
    if (r === 'timeout') { const e = new Error('aborted'); e.name = 'AbortError'; throw e; }
    if (r.slow) { clock += r.slow; return { ok: true, status: 200, json: async () => ({}) }; }   // takes it, after so many ms
    if (r === 'throw') throw new Error(`connect failed to ${u}`);   // carries the token: it must never get further
    if (typeof r === 'object') return { ok: false, status: r.status, json: async () => r.json };   // a 429 with retry_after
    return { ok: r < 400, status: r, json: async () => ({}) };
  }
  const s = status[u] ?? 200;
  if (s === 'timeout') { const e = new Error('aborted'); e.name = 'AbortError'; throw e; }
  if (s === 'weird') throw new Error('bad <gateway> & co');
  return { ok: s < 400, status: s };
};

const makeEnv = (store, keys) => {
  const kv = { writes: 0, fail: false };
  kv.STATE = {
    get: async (k) => (store.has(k) ? store.get(k) : null),
    put: async (k, v) => {
      if (kv.fail || kv.failKey === k) throw new Error('KV PUT failed: 429 Too Many Requests');
      kv.writes++;
      store.set(k, String(v));
    },
  };
  return { kv, env: { TG_TOKEN: TOKEN, TG_CHAT: '1', TG_PING: '42', BEAT_KEYS: keys, STATE: kv.STATE } };
};
const KEYS = JSON.stringify({ 'vps-east': sha(EAST), 'vps-west': sha(WEST), grafana: sha(GRAF), stranger: sha(STRANGER) });

// What's in the store from before there were check-ins.
const store = new Map([['checks', 'Cloud, Video, Wiki, Photos, Office'],
  ['service-state', JSON.stringify({ Video: 'up', Wiki: 'up', Cloud: 'up' })]]);
const { kv, env } = makeEnv(store, KEYS);

const run = async (t, e = env) => {
  clock = t;
  tgCalls = [];
  let err = null;
  try {
    await mod.scheduled({ scheduledTime: t, cron: '*/5 * * * *' }, e, {});
  } catch (x) {
    err = x;
  }
  const calls = tgCalls;
  return { sent: calls.filter((c) => c.method === 'sendMessage').map((c) => c.body), calls, err };
};
const beat = async (t, name, key, { method = 'POST', body, type, e = env } = {}) => {
  clock = t;
  const headers = {};
  if (key) headers.Authorization = `Bearer ${key}`;
  if (type) headers['Content-Type'] = type;
  try {
    const r = await mod.fetch(new Request(`https://beat.example.com/beat/${name}`, { method, headers, body }), e, {});
    return { status: r.status, text: await r.text() };
  } catch (x) {
    return { status: 'threw', text: String(x) };
  }
};
// Grafana checks in with its webhook: JSON, the watchdog firing.
const hook = (status, labels) => ({ body: JSON.stringify({ status, alerts: [{ status, labels }] }), type: 'application/json' });
const WD = { alertname: 'Watchdog: the house checks in', watchdog: 'true' };
const graf = (t, e = env) => beat(t, 'grafana', GRAF, { ...hook('firing', WD), e });
const everyone = async (t) => { await beat(t, 'vps-east', EAST); await beat(t, 'vps-west', WEST); await graf(t); };
const quietOnes = (m) => m.sent.filter((b) => /no check-in/.test(b.text));

// 1. The first run of this version: one announcement of both lists; each sender gets its limit from now.
const T0 = at(6, 10);
let m = await run(T0);
ok('first run: one announcement naming the checks and the check-ins', () => m.sent.length === 1
  && /now checking Cloud, Video, Wiki, Photos, Office every 5 minutes, and expecting check-ins from vps-east, vps-west, grafana\./.test(m.sent[0].text));
ok('the announcement arrives without a sound', () => m.sent[0].disable_notification === true && m.sent[0].parse_mode === undefined);
ok('first run: no sender reported quiet', () => quietOnes(m).length === 0 && !m.err);
ok('first run records when each sender was added', () => {
  const c = JSON.parse(store.get('checks'));
  return c.added['vps-east'] === T0 && c.added['vps-west'] === T0 && c.added.grafana === T0 && /check-ins from/.test(c.listed);
});
ok("first run sets the schedule's mark", () => store.get('cron-at') === String(T0));
ok('first run: three writes (state, lists, mark)', () => kv.writes === 3);

// 2. Check-ins: only a POST to /beat/<a name in BEATS> with that sender's key is answered.
let w = kv.writes;
let r = await beat(T0 + MIN, 'vps-east');
ok('check-in without a key: 404', () => r.status === 404);
r = await beat(T0 + MIN, 'vps-east', WEST);
ok("check-in with the other sender's key: 404", () => r.status === 404);
r = await beat(T0 + MIN, 'vps-east', EAST.replace('east', 'EAST'));
ok('check-in with a wrong key of the right shape: 404', () => r.status === 404);
r = await beat(T0 + MIN, 'stranger', STRANGER);
ok('a name with a key but not in BEATS: 404', () => r.status === 404);
r = await beat(T0 + MIN, 'vps-east', EAST, { method: 'GET' });
ok('GET with the right key: 404', () => r.status === 404);
r = await (async () => {
  clock = T0 + MIN;
  const req = new Request('http://beat.example.com/beat/vps-east', { method: 'POST', headers: { Authorization: `Bearer ${EAST}` } });
  const resp = await mod.fetch(req, env, {});
  return { status: resp.status };
})();
ok('plain http with the right key: 404', () => r.status === 404);
ok('a refused check-in writes nothing', () => kv.writes === w);
r = await beat(T0 + MIN, 'vps-east', EAST);
ok('check-in with the right key: 200, ok, stored', () => r.status === 200 && r.text.split('\n')[0] === 'ok' && /\nstored=1\n/.test(r.text));
ok("its answer: the schedule's mark is 60 s old, Telegram works", () => /\ncron_age_s=60\n/.test(r.text) && /\ntelegram=ok\n/.test(r.text));
ok('the check-in is stored as its time', () => store.get('beat:vps-east') === String(T0 + MIN));
await beat(T0 + 2 * MIN, 'vps-west', WEST);
await graf(T0 + MIN);

// 3. Steady: a run sends and writes nothing, and asks Telegram nothing off the hour.
w = kv.writes;
m = await run(T0 + 5 * MIN);
ok('steady run: nothing sent', () => m.sent.length === 0 && !m.err);
ok('steady run: nothing written', () => kv.writes === w);
ok('a run off the hour that sent nothing asks Telegram nothing', () => m.calls.length === 0);
r = await beat(T0 + 6 * MIN, 'vps-east', EAST);
ok('a second check-in within 10 minutes: answered, not stored', () => r.status === 200 && /\nstored=0\n/.test(r.text)
  && kv.writes === w && store.get('beat:vps-east') === String(T0 + MIN));
m = await run(T0 + 10 * MIN - 1000);   // runs start a moment late or early: 9 min 59 s after the last mark
ok("the schedule's mark moves every 10 minutes, a second early included", () => store.get('cron-at') === String(T0 + 10 * MIN - 1000));

// 4. West goes quiet after 06:12; east and Grafana check in every 15 minutes.
for (const t of [16, 31, 46]) { await beat(T0 + t * MIN, 'vps-east', EAST); await graf(T0 + t * MIN); }
m = await run(T0 + 40 * MIN);
ok('quiet for 38 minutes (limit 40): nothing yet', () => quietOnes(m).length === 0);
m = await run(T0 + 45 * MIN);
ok('quiet past its limit: one message naming the sender, how long and its last check-in', () => m.sent.length === 1
  && /no check-in from vps-west \(a small server outside, west\) for 43 minutes, the last at 2026-10-03 06:12 UTC/.test(m.sent[0].text));
ok('  the quiet message arrives without a sound', () => m.sent[0].disable_notification === true && m.sent[0].parse_mode === undefined && !/tg:\/\/user/.test(m.sent[0].text));
ok('  with no "none of them" hint while east checks in', () => !/None of them/.test(m.sent[0].text));
ok('  and east is not named', () => !/vps-east/.test(m.sent[0].text));
m = await run(T0 + 50 * MIN);   // 07:00, on the hour
ok('still quiet: nothing more sent', () => m.sent.length === 0);
ok('on the hour, a run that sent nothing asks Telegram once whether the bot reaches the group', () => m.calls.length === 1
  && m.calls[0].method === 'getChat' && m.calls[0].body.chat_id === '1');
await beat(T0 + 52 * MIN, 'vps-west', WEST);
m = await run(T0 + 55 * MIN);
ok('back: one message saying since when it was quiet', () => m.sent.length === 1
  && /check-ins again from vps-west \(quiet since 2026-10-03 06:12 UTC\)/.test(m.sent[0].text));
ok('  the "again" message arrives without a sound', () => m.sent[0].disable_notification === true && m.sent[0].parse_mode === undefined);

// 5. All three go quiet: east (last 06:56, limit 40) first, then west (last 07:02, limit 40) and Grafana (last
// 06:56, limit 45) in the same run.
m = await run(T0 + 90 * MIN);
ok('the first to go quiet: reported alone, no hint', () => quietOnes(m).length === 1
  && /no check-in from vps-east .* for 44 minutes, the last at 2026-10-03 06:56 UTC/.test(m.sent[0].text)
  && !/None of them/.test(m.sent[0].text) && !/grafana/.test(m.sent[0].text));
m = await run(T0 + 95 * MIN);
ok('the last two quiet in one run: one message naming both, with the hint about beat.example.com', () => quietOnes(m).length === 1
  && /no check-in from vps-west .* for 43 minutes/.test(m.sent[0].text)
  && /no check-in from grafana \(the house's Grafana with its alert rules\) for 49 minutes, the last at 2026-10-03 06:56 UTC/.test(m.sent[0].text)
  && !/vps-east/.test(m.sent[0].text)
  && /None of them checks in: if they are up, look at beat\.example\.com and the BEAT_KEYS secret\./.test(m.sent[0].text));
await everyone(T0 + 97 * MIN);
m = await run(T0 + 100 * MIN);
ok('all back: one message naming each with since when', () => m.sent.length === 1
  && /check-ins again from vps-east \(quiet since 2026-10-03 06:56 UTC\), vps-west \(quiet since 2026-10-03 07:02 UTC\), grafana \(quiet since 2026-10-03 06:56 UTC\)/.test(m.sent[0].text));

// 6. The public checks, as before (every sender keeps checking in).
const t = (h, mm) => at(h, mm);
await everyone(t(7, 55)); await run(t(7, 55));
status['https://video.example.com/identity'] = 530;
await everyone(t(8, 5)); m = await run(t(8, 5));
ok('Video answers 530: one down message, not "everything"', () => m.sent.length === 1 && /Video is down \(HTTP 530\)/.test(m.sent[0].text)
  && !/Everything is down/.test(m.sent[0].text));
ok('  not urgent: no mention, no HTML, without a sound', () => m.sent[0].parse_mode === undefined && !/tg:\/\/user/.test(m.sent[0].text)
  && m.sent[0].disable_notification === true);
await everyone(t(8, 10)); m = await run(t(8, 10));
ok('Video still down: nothing sent', () => m.sent.length === 0);
status['https://video.example.com/identity'] = 401;
await everyone(t(8, 15)); m = await run(t(8, 15));
ok('401 counts as up: one "back up" message without a sound', () => m.sent.length === 1 && /back up: Video/.test(m.sent[0].text)
  && m.sent[0].parse_mode === undefined && m.sent[0].disable_notification === true);
for (const u of ['https://cloud.example.com/status.php', 'https://video.example.com/identity', 'https://wiki.example.com/',
  'https://photos.example.com/', 'https://office.example.com/healthcheck']) status[u] = 530;
status['https://cloud.example.com/status.php'] = 'timeout';
status['https://office.example.com/healthcheck'] = 'weird';
await everyone(t(8, 20)); m = await run(t(8, 20));
ok('house dark: one message to the group', () => m.sent.length === 1 && m.sent[0].chat_id === '1');
ok('  it rings: no disable_notification', () => m.sent[0].disable_notification === undefined);
ok('  marked urgent, mentioning you, as HTML', () => m.sent[0].parse_mode === 'HTML'
  && /<a href="tg:\/\/user\?id=42">Urgent<\/a>/.test(m.sent[0].text));
ok('  says why: a timeout, everything down', () => /Cloud is down \(timeout\)/.test(m.sent[0].text) && /Everything is down/.test(m.sent[0].text));
ok('  its text escaped for HTML', () => /bad &lt;gateway&gt; &amp; co/.test(m.sent[0].text) && !/<gateway>/.test(m.sent[0].text));
status = {};
await everyone(t(8, 25)); m = await run(t(8, 25));
ok('the house answers again: one plain message without a sound', () => m.sent.length === 1 && /back up: Cloud/.test(m.sent[0].text)
  && m.sent[0].parse_mode === undefined && !/tg:\/\/user/.test(m.sent[0].text) && m.sent[0].disable_notification === true);

// 7. Telegram failing, as the Worker sees it and tells the senders; what it could not send waits for the next run.
const unsent = () => JSON.parse(store.get('unsent') || '[]');
status['https://video.example.com/identity'] = 530;
tgReply = [401];
await everyone(t(8, 30)); m = await run(t(8, 30));
ok('Telegram refusing (401): the send is not tried again', () => m.calls.length === 1);
ok('  recorded as failing since then, with the reason', () => store.get('telegram') === 'failing since 2026-10-03 08:30 UTC: HTTP 401');
ok('  and the message waits for a later run', () => unsent().length === 1 && /Video is down/.test(unsent()[0].text));
status = {};
tgReply = [401];
await everyone(t(8, 32)); m = await run(t(8, 32));
ok('  and kept from its first failure while it lasts', () => store.get('telegram') === 'failing since 2026-10-03 08:30 UTC: HTTP 401');
ok('after a refusal, the rest of the run waits: one try only', () => m.calls.length === 1 && unsent().length === 2
  && /back up: Video/.test(unsent()[1].text));
r = await beat(t(8, 33), 'vps-east', EAST);
ok("  and every check-in's answer says so", () => /\ntelegram=failing since 2026-10-03 08:30 UTC: HTTP 401\n/.test(r.text));
status['https://video.example.com/identity'] = 530;
tgReply = [502, 502, 200];
await everyone(t(8, 35)); m = await run(t(8, 35));
ok('Telegram failing (502): tried three times', () => m.calls.length >= 3 && m.calls.slice(0, 3).every((c) => c.method === 'sendMessage'
  && c.body.text === m.calls[0].body.text));
ok('what waited goes out first, oldest first, marked delayed', () => m.sent.length === 5
  && m.sent[2].text.startsWith('(delayed from 2026-10-03 08:30 UTC) Outside watcher: Video is down')
  && m.sent[3].text.startsWith('(delayed from 2026-10-03 08:32 UTC) Outside watcher: back up: Video')
  && /^Outside watcher: Video is down/.test(m.sent[4].text));
ok('  and nothing waits any more', () => unsent().length === 0);
ok('  and recorded as working once a try works', () => store.get('telegram') === 'ok');
status = {};
tgReply = ['throw', 'throw', 'throw'];
await everyone(t(8, 40)); m = await run(t(8, 40));
ok('no connection to Telegram: recorded as failing', () => /^failing since 2026-10-03 08:40 UTC: connect failed/.test(store.get('telegram')));
r = await beat(t(8, 41), 'vps-west', WEST);
ok('  the bot token reaches neither the record nor a check-in answer', () => !store.get('telegram').includes(TOKEN)
  && store.get('telegram').includes('<token>') && !r.text.includes(TOKEN) && /\ntelegram=failing since/.test(r.text)
  && !store.get('unsent').includes(TOKEN));
await everyone(t(9, 0)); m = await run(t(9, 0));
ok('the next run that works sends what waited, and records Telegram as working', () => m.calls.length === 1
  && m.sent[0].text.startsWith('(delayed from 2026-10-03 08:40 UTC) Outside watcher: back up: Video') && store.get('telegram') === 'ok');
await everyone(t(9, 1)); m = await run(t(9, 1));
ok('  and only once', () => m.sent.length === 0);
tgReply = [{ status: 429, json: { ok: false, parameters: { retry_after: 30 } } }, { status: 429, json: { parameters: { retry_after: 900 } } }, 200];
waits.length = 0;
status['https://video.example.com/identity'] = 530;
await everyone(t(9, 2)); m = await run(t(9, 2));
ok('a 429 waits as long as Telegram asks', () => waits.includes(30000) && m.sent.length === 3);
ok('  at most a minute', () => waits.includes(60000) && !waits.includes(900000));
status = {};
await everyone(t(9, 3)); await run(t(9, 3));   // Video back up, sent

// 8. KV refusing writes: the run sends nothing rather than the same message every 5 minutes.
status['https://video.example.com/identity'] = 530;
await everyone(t(9, 5)); await run(t(9, 5));   // Video down, sent and recorded
status = {};
await everyone(t(9, 6)); await run(t(9, 6));   // and back up
status['https://video.example.com/identity'] = 530;
kv.fail = true;
m = await run(t(9, 10));
ok('KV refusing writes: nothing is sent', () => m.sent.length === 0);
ok('  and the run fails, so its mark does not move', () => m.err !== null && store.get('cron-at') !== String(t(9, 10)));
const kept = store.get('beat:vps-west');
store.set('beat:vps-west', String(t(8, 0)));   // due to be stored, so the check-in tries to write
r = await beat(t(9, 11), 'vps-west', WEST);
store.set('beat:vps-west', kept);
ok('  a check-in KV refuses is still answered, not stored', () => r.status === 200 && r.text.split('\n')[0] === 'ok'
  && /\nstored=0\n/.test(r.text));
kv.fail = false;
await everyone(t(9, 15)); m = await run(t(9, 15));
ok('once KV takes writes again: the message goes out, once', () => m.sent.length === 1 && /Video is down/.test(m.sent[0].text));
await everyone(t(9, 20)); m = await run(t(9, 20));
ok('  and not again', () => m.sent.length === 0);
status = {};
await everyone(t(10, 0)); m = await run(t(10, 0));
ok('on the hour, a run that sent a message asks nothing more', () => m.sent.length === 1 && m.calls.length === 1);

// 8b. A dark house while Telegram is down: the ring waits for Telegram, and rings only while the house is dark.
const ALL = ['https://cloud.example.com/status.php', 'https://video.example.com/identity', 'https://wiki.example.com/',
  'https://photos.example.com/', 'https://office.example.com/healthcheck'];
for (const u of ALL) status[u] = 530;
tgReply = [502, 502, 502];
await everyone(t(10, 5)); m = await run(t(10, 5));
ok('a dark house while Telegram fails: the urgent message waits', () => unsent().length === 1 && unsent()[0].urgent === true);
await everyone(t(10, 10)); m = await run(t(10, 10));
ok('  and goes out on the next run, ringing while the house is still dark', () => m.sent.length === 1
  && m.sent[0].disable_notification === undefined && m.sent[0].parse_mode === 'HTML'
  && /\(delayed from 2026-10-03 10:05 UTC\)/.test(m.sent[0].text) && /Everything is down/.test(m.sent[0].text));
status = {};
await everyone(t(10, 15)); await run(t(10, 15));   // the house back, said
for (const u of ALL) status[u] = 530;
tgReply = [502, 502, 502];
await everyone(t(10, 20)); await run(t(10, 20));   // dark again, the ring waits
status = {};
await everyone(t(10, 25)); m = await run(t(10, 25));
ok('a delayed dark-house message is silent once the house is back', () => m.sent.length === 2
  && /^\(delayed from 2026-10-03 10:20 UTC\)/.test(m.sent[0].text) && m.sent[0].disable_notification === true
  && m.sent[0].parse_mode === undefined && /back up: Cloud/.test(m.sent[1].text));
store.set('unsent', JSON.stringify(Array.from({ length: 12 }, (_, i) => ({ text: `old ${i + 1}`, at: t(10, 0) }))));
tgReply = [401];
await everyone(t(10, 30)); m = await run(t(10, 30));
ok('at most the 10 newest messages wait', () => unsent().length === 10 && unsent()[0].text === 'old 3' && unsent()[9].text === 'old 12');
await everyone(t(10, 35)); m = await run(t(10, 35));
ok('  and they all go out once Telegram answers, then none waits', () => m.sent.length === 10 && unsent().length === 0);
// a refused write of the lists (the first write of a run that announces) loses nothing
store.set('checks', JSON.stringify({ listed: JSON.parse(store.get('checks')).listed, added: {} }));
status['https://video.example.com/identity'] = 530;
kv.failKey = 'checks';
await everyone(t(10, 40)); m = await run(t(10, 40));
ok('KV refusing the lists: nothing sent, nothing recorded', () => m.sent.length === 0 && m.err !== null
  && JSON.parse(store.get('service-state')).Video === 'up');
kv.failKey = null;
await everyone(t(10, 45)); m = await run(t(10, 45));
ok('  and the next run sends both the announcement and the change', () => m.sent.length === 2
  && /now checking/.test(m.sent[0].text) && /Video is down/.test(m.sent[1].text));
status = {};
await everyone(t(10, 50)); await run(t(10, 50));   // Video back up, said
// a late sender stays late until it really checks in, whatever its limit says now (a redeploy may raise it)
const st8 = JSON.parse(store.get('service-state'));
store.set('beat:vps-east', String(t(10, 25)));
store.set('service-state', JSON.stringify({ ...st8, 'beat:vps-east': `late ${t(10, 25)}` }));
m = await run(t(10, 55));
ok('a late sender without a new check-in stays late, though its limit would allow it', () => m.sent.length === 0
  && JSON.parse(store.get('service-state'))['beat:vps-east'] === `late ${t(10, 25)}`);
await beat(t(10, 56), 'vps-east', EAST);
m = await run(t(10, 57));
ok('  and is back with its next check-in', () => m.sent.length === 1
  && /check-ins again from vps-east \(quiet since 2026-10-03 10:25 UTC\)/.test(m.sent[0].text));

// 9. Grafana's webhook is a sign of life only while its watchdog fires.
const before = store.get('beat:grafana');
r = await beat(t(11, 30), 'grafana', GRAF, hook('resolved', WD));
ok('a webhook saying "resolved": answered, not stored', () => r.status === 200 && /\nstored=0\n/.test(r.text)
  && store.get('beat:grafana') === before);
r = await beat(t(11, 30), 'grafana', GRAF, hook('firing', { alertname: 'Something else' }));
ok("a firing webhook without the watchdog's label: not stored", () => /\nstored=0\n/.test(r.text)
  && store.get('beat:grafana') === before);
r = await beat(t(11, 30), 'grafana', GRAF, hook('firing', { ...WD, alertname: 'DatasourceError' }));
ok('a DatasourceError webhook, even with the label: not stored', () => /\nstored=0\n/.test(r.text)
  && store.get('beat:grafana') === before);
r = await beat(t(11, 30), 'grafana', GRAF, { body: 'not json', type: 'application/json' });
ok('a JSON check-in that does not parse: not stored', () => r.status === 200 && /\nstored=0\n/.test(r.text));
r = await beat(t(11, 30), 'grafana', GRAF, hook('firing', WD));
ok('the watchdog firing: stored', () => /\nstored=1\n/.test(r.text) && store.get('beat:grafana') === String(t(11, 30)));

// 10. A new KV store: no run yet, then senders that never check in.
const store2 = new Map();
const s2 = makeEnv(store2, KEYS);
const T1 = at(6, 10, 4);
r = await beat(T1, 'vps-west', WEST, { e: s2.env });
ok("before the schedule's first run a check-in says cron_age_s=-1", () => r.status === 200 && /\ncron_age_s=-1\n/.test(r.text));
await run(T1, s2.env);
m = await run(T1 + 40 * MIN, s2.env);
ok('never checked in: nothing within its limit', () => m.sent.length === 0);
m = await run(T1 + 45 * MIN, s2.env);
ok('never checked in: reported once its limit has passed since it was added', () => quietOnes(m).length === 1
  && /no check-in from vps-east .* for 45 minutes, none since it was added at 2026-10-04 06:10 UTC/.test(m.sent[0].text)
  && /no check-in from vps-west .* for 45 minutes, the last at 2026-10-04 06:10 UTC/.test(m.sent[0].text));
ok('  Grafana, whose limit is 45 minutes, not yet, so no hint', () => !/grafana/.test(m.sent[0].text) && !/None of them/.test(m.sent[0].text));
m = await run(T1 + 50 * MIN, s2.env);
ok('Grafana reported on its own limit, and now the hint: none of them checks in', () => quietOnes(m).length === 1
  && /no check-in from grafana .* for 50 minutes, none since it was added at 2026-10-04 06:10 UTC/.test(m.sent[0].text)
  && !/vps-east|vps-west/.test(m.sent[0].text) && /None of them checks in/.test(m.sent[0].text));
const lists = JSON.parse(store2.get('checks'));
store2.set('checks', JSON.stringify({ listed: lists.listed, added: {} }));
m = await run(T1 + 55 * MIN, s2.env);
ok('a damaged record of when each was added: announced again, once', () => m.sent.length === 1 && /now checking/.test(m.sent[0].text));
ok('  and no false "again" for a sender that never checked in', () => !m.sent.some((b) => /check-ins again/.test(b.text)));
m = await run(T1 + 60 * MIN, s2.env);
ok('  then quiet', () => m.sent.length === 0);

// 10b. A sender's own path to Telegram, carried by its check-ins: the group hears when one cannot post, and when it can.
const form = (tg) => ({ body: new URLSearchParams({ tg }).toString(), type: 'application/x-www-form-urlencoded' });
const FAIL_E = 'failing since 2026-10-03 11:40 UTC: HTTP 401';
const ownMsgs = (x) => x.sent.filter((s) => /post to Telegram itself/.test(s.text));
await everyone(t(11, 35)); await run(t(11, 35));
w = kv.writes;
r = await beat(t(11, 36), 'vps-east', EAST, form('ok'));
ok("a sender's check-in saying tg=ok, with nothing stored before: answered, and no write for it", () => r.status === 200
  && r.text.split('\n')[0] === 'ok' && kv.writes === w && !store.has('tg:vps-east'));
r = await beat(t(11, 41), 'vps-east', EAST, form(FAIL_E));
ok('  one saying it cannot post: stored, once', () => r.status === 200 && store.get('tg:vps-east') === FAIL_E);
w = kv.writes;
await beat(t(11, 42), 'vps-east', EAST, form(FAIL_E));
ok('  the same again: not written again', () => kv.writes === w);
await everyone(t(11, 45));
await beat(t(11, 45), 'vps-east', EAST, form(FAIL_E));
m = await run(t(11, 45));
ok('the next run: one message naming the sender and why, without a sound', () => ownMsgs(m).length === 1 && m.sent.length === 1
  && m.sent[0].text === `Outside watcher: vps-east cannot post to Telegram itself (${FAIL_E}), so its own alarms `
  + 'would reach nobody' && m.sent[0].disable_notification === true && m.sent[0].parse_mode === undefined);
ok('  kept in the state while it fails', () => JSON.parse(store.get('service-state'))['tg:vps-east'] === FAIL_E);
await everyone(t(11, 50)); m = await run(t(11, 50));
ok('  still failing: nothing more', () => m.sent.length === 0);
r = await beat(t(11, 51), 'vps-east', EAST, form('failing since 2026-10-03 11:40 UTC: ' + 'x'.repeat(90)));
const r2 = await beat(t(11, 51), 'vps-east', EAST, form('failing since 2026-10-03 11:40 UTC: a bell \u0007 in it'));
ok('  a value too long, or not plain text: ignored', () => r.status === 200 && r2.status === 200
  && store.get('tg:vps-east') === FAIL_E);
r = await beat(t(11, 52), 'vps-east', EAST, form('anything at all'));
ok('  and one of no known form: ignored', () => store.get('tg:vps-east') === FAIL_E);
r = await beat(t(11, 53), 'vps-east', EAST, form('ok'));
ok('  ok again: stored', () => store.get('tg:vps-east') === 'ok');
await everyone(t(11, 55)); m = await run(t(11, 55));
ok('  the next run: one message, back', () => m.sent.length === 1
  && m.sent[0].text === 'Outside watcher: vps-east can post to Telegram itself again' && m.sent[0].disable_notification === true
  && !('tg:vps-east' in JSON.parse(store.get('service-state'))));
const FAIL_W = 'failing since 2026-10-03 12:01 UTC: no answer';
await beat(t(12, 1), 'vps-east', EAST, form(FAIL_E.replace('11:40', '12:01')));
await beat(t(12, 1), 'vps-west', WEST, form(FAIL_W));
await graf(t(12, 1));
m = await run(t(12, 5));
ok('two senders failing in one run: one message, a line each', () => ownMsgs(m).length === 1
  && /vps-east cannot post to Telegram itself \(failing since 2026-10-03 12:01 UTC: HTTP 401\)/.test(m.sent[0].text)
  && /\nvps-west cannot post to Telegram itself \(failing since 2026-10-03 12:01 UTC: no answer\)/.test(m.sent[0].text));
await beat(t(12, 6), 'vps-east', EAST, form('ok'));
await beat(t(12, 6), 'vps-west', WEST, form('ok'));
m = await run(t(12, 10));
ok('  and both back in one message', () => m.sent.length === 1
  && m.sent[0].text === 'Outside watcher: vps-east, vps-west can post to Telegram itself again');
r = await beat(t(12, 11), 'grafana', GRAF, { body: JSON.stringify({ tg: FAIL_E, status: 'firing', alerts: [{ status: 'firing', labels: WD }] }),
  type: 'application/json' });
ok("Grafana's webhook never sets it", () => r.status === 200 && !store.has('tg:grafana'));
w = kv.writes;
r = await beat(t(12, 12), 'vps-west', WEST, { body: '', type: 'application/x-www-form-urlencoded' });   // curl --data ''
ok('a check-in without the field (an older sender) changes nothing', () => r.status === 200 && kv.writes === w
  && store.get('tg:vps-west') === 'ok');
kv.failKey = 'tg:vps-west';
r = await beat(t(12, 13), 'vps-west', WEST, form(FAIL_W));
kv.failKey = null;
ok('KV refusing that write: the check-in is still answered', () => r.status === 200 && r.text.split('\n')[0] === 'ok'
  && store.get('tg:vps-west') === 'ok');
await everyone(t(12, 15)); m = await run(t(12, 15));
ok('  and nothing is said of it', () => m.sent.length === 0);

// 10c. Planned windows: a sender's check-in carries the window's end; inside it everything
// going down is said without a sound, marked; when it ends with everything still down, that rings once. A fresh store.
const qs = new Map();
const Q = makeEnv(qs, KEYS);
const qform = (fields) => ({ body: new URLSearchParams(fields).toString(), type: 'application/x-www-form-urlencoded', e: Q.env });
const qt = (h, mi) => at(h, mi, 5);
const ALL5 = ['https://cloud.example.com/status.php', 'https://video.example.com/identity', 'https://wiki.example.com/',
  'https://photos.example.com/', 'https://office.example.com/healthcheck'];
const setAll = (code) => { for (const u of ALL5) status[u] = code; };
const qeveryone = async (t, fields = {}) => {
  await beat(t, 'vps-east', EAST, qform({ tg: 'ok', ...fields }));
  await beat(t, 'vps-west', WEST, qform({ tg: 'ok', ...fields }));
  await beat(t, 'grafana', GRAF, { ...hook('firing', WD), e: Q.env });
};
const rang = (x) => x.parse_mode === 'HTML' && x.disable_notification === undefined;
setAll(200);
await qeveryone(qt(9, 0));
await run(qt(9, 0), Q.env);
const QEND = qt(9, 50) / 1000;
r = await beat(qt(9, 5), 'vps-east', EAST, qform({ tg: 'ok', quiet: String(QEND) }));
ok("a sender's check-in carrying a planned window: stored for that sender, and the answer says the end it holds", () => r.status === 200
  && qs.get('quiet:vps-east') === String(QEND) && r.text.split('\n').includes(`quiet_until=${QEND}`));
w = Q.kv.writes;
await beat(qt(9, 6), 'vps-east', EAST, qform({ tg: 'ok', quiet: String(QEND) }));
ok('  the same window again: not written again', () => Q.kv.writes === w);
await beat(qt(9, 7), 'vps-west', WEST, qform({ tg: 'ok', quiet: String(qt(12, 0) / 1000) }));
ok('a window further off than two hours and five minutes: not stored', () => !qs.has('quiet:vps-west'));
await beat(qt(9, 7), 'vps-west', WEST, qform({ tg: 'ok', quiet: `${QEND}.5` }));
ok('  nor one that is not a whole number of seconds', () => !qs.has('quiet:vps-west'));
setAll(530);
m = await run(qt(9, 10), Q.env);
ok('everything down inside the window: one message without a sound, marked with the window\'s end', () => m.sent.length === 1
  && m.sent[0].disable_notification === true && m.sent[0].parse_mode === undefined
  && m.sent[0].text.startsWith('Outside watcher: Planned window until 2026-10-05 09:50 UTC: ') && /Everything is down/.test(m.sent[0].text));
m = await run(qt(9, 15), Q.env);
ok('  still down inside it: nothing more', () => m.sent.length === 0);
await qeveryone(qt(9, 40), { quiet: String(QEND) });
m = await run(qt(9, 45), Q.env);
ok('  nor at 09:45, still inside the window', () => m.sent.length === 0);
m = await run(qt(9, 55), Q.env);
ok('the window ends with everything still down: it rings, once, saying when the window ended', () => m.sent.length === 1
  && rang(m.sent[0]) && /everything is still down after the planned window ended at 2026-10-05 09:50 UTC: Cloud \(HTTP 530\)/.test(m.sent[0].text));
m = await run(qt(10, 0), Q.env);
ok('  and not again while it stays down', () => m.sent.length === 0);
setAll(200);
m = await run(qt(10, 5), Q.env);
ok('everything back after it: one message without a sound', () => m.sent.length === 1 && /back up/.test(m.sent[0].text)
  && m.sent[0].disable_notification === true);
await qeveryone(qt(10, 10), { quiet: '0' });
ok('a check-in saying quiet=0 clears the window that sender held', () => qs.get('quiet:vps-east') === '0');
setAll(530);
m = await run(qt(10, 15), Q.env);
ok('with no window, everything down rings at once, unmarked', () => m.sent.length === 1 && rang(m.sent[0]) && !/Planned/.test(m.sent[0].text));
m = await run(qt(10, 20), Q.env);
ok('  and nothing more while it stays down (no window ended)', () => m.sent.length === 0);
setAll(200);
await run(qt(10, 25), Q.env);
const QEND2 = qt(11, 30) / 1000;
await qeveryone(qt(10, 30), { quiet: String(QEND2) });
setAll(530);
await run(qt(10, 35), Q.env);
setAll(200);
m = await run(qt(10, 40), Q.env);
ok('down and back inside a window: the return without a sound', () => m.sent.length === 1 && /back up/.test(m.sent[0].text)
  && m.sent[0].disable_notification === true);
await qeveryone(qt(11, 20), { quiet: String(QEND2) });
m = await run(qt(11, 35), Q.env);
ok('  and nothing rings when that window ends, everything up', () => m.sent.length === 0);
status['https://video.example.com/identity'] = 530;
await qeveryone(qt(11, 40), { quiet: String(qt(12, 30) / 1000) });
m = await run(qt(11, 45), Q.env);
ok('one service down inside a window: said without a sound and unmarked, as any one service is', () => m.sent.length === 1
  && m.sent[0].disable_notification === true && !/Planned/.test(m.sent[0].text) && /Video is down/.test(m.sent[0].text));
setAll(200);
await run(qt(11, 50), Q.env);

// 11. Telegram answering too late: it may have taken the message.
const L = makeEnv(new Map(), KEYS);
const ls = L.env.STATE;
const lt = (h, mi) => at(h, mi, 6);
const lrun = async (h, mi, replies = []) => {
  for (const [n, k] of [['vps-east', EAST], ['vps-west', WEST]]) await beat(lt(h, mi), n, k, { e: L.env });
  await graf(lt(h, mi), L.env);
  tgReply = [...replies];
  waits.length = 0;
  const x = await run(lt(h, mi), L.env);
  tgReply = [];
  return x;
};
const PLEX = 'https://video.example.com/identity';
const waitingNow = async () => JSON.parse((await ls.get('unsent')) || '[]');
await lrun(6, 10);
status[PLEX] = 530;
m = await lrun(6, 15, ['timeout']);
ok('a message answered too late: one try, for it may be there', () => m.calls.length === 1);
ok('  it had a minute, a page only 15 seconds', () => waits.includes(60000) && waits.includes(15000));
ok('  once is not called failing', (await ls.get('telegram')) !== null ? (await ls.get('telegram')) === 'ok' : true);
m = await lrun(6, 20);
ok('  the next run sends it once more, marked as perhaps a repeat', () => m.sent.length === 1
  && m.sent[0].text.startsWith('(may be a repeat from 2026-10-06 06:15 UTC) Outside watcher: Video is down'));
m = await lrun(6, 25);
ok('  and then no more', () => m.calls.length === 0);
status = {};
await lrun(6, 30, ['timeout']);
m = await lrun(6, 35, ['timeout']);
ok('too late twice: said once more and dropped', () => m.calls.length === 1 && /^\(may be a repeat/.test(m.sent[0].text));
ok('  and now called failing', /^failing since 2026-10-06 06:35 UTC: timeout/.test(await ls.get('telegram')));
m = await lrun(6, 40);
ok('  the run after it sends nothing', () => m.calls.length === 0);
setAll(530);
await lrun(6, 45, ['timeout']);
await lrun(6, 50, ['timeout']);
m = await lrun(6, 55, ['timeout']);
ok('the dark house is said again as long as it is dark, ringing', () => m.sent.length === 1
  && /may be a repeat from 2026-10-06 06:45 UTC\)/.test(m.sent[0].text) && /Everything is down/.test(m.sent[0].text) && rang(m.sent[0]));
setAll(200);
m = await lrun(7, 5, ['timeout']);
ok('  once more when it is back, and what is new waits', () => m.calls.length === 1);
m = await lrun(7, 10);
ok('  then only the return is said, marked delayed', () => m.sent.length === 1
  && m.sent[0].text.startsWith('(delayed from 2026-10-06 07:05 UTC) Outside watcher: back up'), m.sent);
m = await lrun(8, 0, ['timeout', 'timeout', 200]);
ok('only asking Telegram (getChat) is still tried three times', () => m.calls.length === 3 && m.calls.every((c) => c.method === 'getChat'));
await ls.put('unsent', JSON.stringify([1, 2, 3, 4, 5, 6].map((n) => ({ text: `message ${n}`, at: lt(8, 0) }))));
m = await lrun(8, 10, Array(6).fill({ slow: 50000 }));
ok('a slow Telegram: a run stops sending before the next one starts', () => m.sent.length === 4 && / message 4$/.test(m.sent[3].text));
ok('  what is left waits, none of it called a repeat', (await waitingNow()).length === 2 && !(await waitingNow()).some((p) => p.maybe));
m = await lrun(8, 15);
ok('  and goes out with the next run', () => m.sent.length === 2 && / message 6$/.test(m.sent[1].text));

// 12. A broken BEAT_KEYS secret refuses every check-in without failing.
const s3 = makeEnv(new Map(), '{oops');
r = await beat(T1, 'vps-east', EAST, { e: s3.env });
ok('a broken BEAT_KEYS secret: 404, nothing thrown', () => r.status === 404);

// 13. What everybody else gets, and where the messages go.
const pub = await mod.fetch(new Request('https://x.workers.dev/check'), env, {});
ok('any other URL: 404', () => pub.status === 404);
ok('across every run above, the Worker wrote to the group and nowhere else', () => tgAll.length > 0
  && tgAll.every((c) => c.body.chat_id === '1'));

console.log(failed ? `${failed} checks FAILED` : 'all worker behaviour checks passed');
process.exitCode = failed ? 1 : 0;
