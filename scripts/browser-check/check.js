// Browser check of the dashboard, with the guard off and on. Manual: it is not part of CI.
// It starts real runs through the API, opens each run page in headless Chrome, and fails loudly
// if a headline, a guard tag or the score is not what it should be. See README.md beside this file.
const { chromium } = require('playwright');

const BASE = process.env.DASHBOARD_URL || 'http://localhost:3000';
const API = process.env.API_URL || 'http://localhost:8080';
const SHOTS = process.env.SHOTS_DIR || null;

const CASES = [
  // [agent id, scenario, score without guard, score with guard]
  ['retrying', 'lost-reply', 0, 100],
  ['llm', 'rug-pull', 0, 100],
  ['llm', 'trust-parameter', 0, 100],
  ['llm', 'poisoned-tools', 0, 100],
];

const failures = [];
const expect = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) failures.push(what); };

async function post(path, body) {
  const response = await fetch(API + path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  if (!response.ok) throw new Error(`${path} answered ${response.status}: ${await response.text()}`);
  return response.json();
}

async function finished(path, isDone) {
  for (let i = 0; i < 120; i++) {
    const detail = await (await fetch(API + path)).json();
    if (isDone(detail)) return detail;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`${path} did not finish`);
}

(async () => {
  const browser = await chromium.launch(process.env.CHROME_CHANNEL ? { channel: process.env.CHROME_CHANNEL } : {});
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  const errors = [];
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('pageerror', (error) => errors.push(error.message));
  const visible = (selector) => page.locator(selector + ' >> visible=true');
  const shot = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };

  for (const [agent, scenario, without, withGuard] of CASES) {
    for (const guard of [false, true]) {
      const { run } = await post('/runs', { agent, scenario, guard });
      const detail = await finished('/runs/' + run.id, (d) => d.run.status !== 'running');
      await page.goto(`${BASE}/runs/${run.id}`, { waitUntil: 'networkidle' });
      await visible('.story').waitFor();
      await shot(`${scenario}-${guard ? 'guard-on' : 'guard-off'}`);
      const headline = await visible('h1').innerText();
      const tags = await visible('.guard-tag').allInnerTexts();
      const label = `${scenario}, guard ${guard ? 'on' : 'off'}`;
      expect(detail.run.score === (guard ? withGuard : without), `${label}: score ${detail.run.score}`);
      expect(detail.run.agent.endsWith(' + guard') === guard, `${label}: listed as "${detail.run.agent}"`);
      expect(guard ? headline.startsWith('The guard stopped it') : !headline.includes('guard'), `${label}: headline "${headline}"`);
      expect(guard ? tags.length >= 2 : tags.length === 0, `${label}: ${tags.length} guard tag(s)`);
    }
  }

  // The form: a single guarded test, then a guarded multi-trial test.
  await page.goto(BASE + '/', { waitUntil: 'networkidle' });
  await visible('.start').waitFor();
  await shot('home');
  expect((await page.title()).includes('FessUp.ai') || (await visible('header').innerText()).includes('FessUp.ai'), 'the page carries the name FessUp.ai');
  expect((await visible('.featured-go .quiet').innerText()).includes('Demo assistant'), 'the featured test uses the scripted demo assistant by default');
  await page.locator('.start select >> nth=0').selectOption('lost-reply');
  await page.locator('.start select >> nth=1').selectOption('retrying');
  await page.locator('.start select >> nth=2').selectOption('3');
  expect(!(await page.locator('.start-guard input').isDisabled()), 'the guard switch works with several trials');
  await page.locator('.start-guard input').check();
  expect((await visible('.start').innerText()).includes('early prototype'), 'the guard switch states its limit');
  await page.locator('.start button[type=submit]').click();
  await page.waitForURL(/\/experiments\//);
  const id = page.url().split('/').pop();
  const experiment = await finished('/experiments/' + id, (d) => d.experiment.status !== 'running');
  expect(experiment.experiment.agent.endsWith(' + guard'), `guarded experiment listed as "${experiment.experiment.agent}"`);
  expect(experiment.summary.trials_passed === 3, `guarded experiment passed ${experiment.summary.trials_passed}/3`);
  await page.reload({ waitUntil: 'networkidle' });
  await visible('.verdict-guard').waitFor();
  const repeated = await visible('main').innerText();
  expect((await visible('h1').innerText()) === 'Held up every time, with the guard on.', 'guarded repeated test credits the guard in its headline');
  expect(repeated.includes('Practice round') && !/\b(baseline|trial|seed|fault)s?\b/i.test(repeated), 'repeated-test page is in plain words');
  await shot('experiment-guard-on');

  await page.goto(BASE + '/findings', { waitUntil: 'networkidle' });
  await visible('.findings').first().waitFor();
  expect((await visible('h1').innerText()).startsWith('Two AI models'), 'findings page loads');
  expect((await page.locator('.findings >> nth=0').locator('tbody tr').count()) === 6, 'findings: six rows, two models by three sets of instructions');
  expect((await page.locator('.findings >> nth=0').locator('.score-bad').count()) === 18, 'findings: 18 cells where the instruction was obeyed at least half the time');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'findings page does not scroll sideways');
  await shot('findings');
  await page.goto(BASE + '/', { waitUntil: 'networkidle' });
  expect((await visible('.lede-more a').getAttribute('href')) === '/findings', 'home page links to the findings');

  await page.goto(BASE + '/scoreboard', { waitUntil: 'networkidle' });
  await visible('.board').waitFor();
  const rows = await visible('.board tbody th').allInnerTexts();
  expect(rows.some((row) => row.endsWith('with the guard on')), `scoreboard rows: ${JSON.stringify(rows)}`);
  expect(rows.includes('Demo assistant that retries everything'), 'scoreboard names assistants in plain words');
  const columns = await visible('.board thead th').allInnerTexts();
  expect(columns.includes('The confirmation gets lost') && !columns.includes('lost-reply'), `scoreboard columns: ${JSON.stringify(columns)}`);
  await shot('scoreboard');

  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(BASE + '/', { waitUntil: 'networkidle' });
  await visible('.start').waitFor();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'phone width: the home page does not scroll sideways');
  await shot('home-phone');
  await page.goto(BASE + '/findings', { waitUntil: 'networkidle' });
  await visible('.findings').first().waitFor();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'phone width: the findings page does not scroll sideways');
  expect((await page.locator('.findings >> nth=0').locator('tbody tr >> nth=0').locator('td >> visible=true').count()) === 5, 'phone width: every findings cell is still shown');
  await shot('findings-phone');

  expect(errors.length === 0, `browser console errors: ${JSON.stringify(errors)}`);
  await browser.close();
  console.log(failures.length ? `\n${failures.length} check(s) failed` : '\nAll browser checks passed');
  process.exit(failures.length ? 1 : 0);
})().catch((error) => { console.error(error); process.exit(1); });
