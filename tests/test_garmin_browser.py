"""The browser pull script (connectors/garmin_pull.js), run in Node with a fake Garmin Connect."""
import json, os, shutil, subprocess, unittest

from trainingload.connectors import garmin

NODE = shutil.which('node')
HARNESS = r'''
const [script, opts] = [require('fs').readFileSync(0, 'utf8'), JSON.parse(process.argv[1])];
const win = {}, urls = []; let saved = null; const Real = Date;
class Now extends Real { constructor(...a) { a.length ? super(...a) : super(opts.now); } static now() { return +new Real(opts.now); } }
const doc = { querySelector: () => ({ content: 'x' }), createElement: () => ({ click() {}, remove() {} }), body: { appendChild() {} } };
const ok = (j) => ({ ok: true, status: 200, json: async () => j });
const fetch_ = async (u) => {
  urls.push(u);
  if (u.includes('/activities/search')) {
    const start = +u.match(/start=(\d+)/)[1];
    if (start >= 100) return opts.listFails ? { ok: false, status: 404, text: async () => 'no' } : ok([]);
    return ok([{ activityId: 1, ownerFullName: 'Some One', startLatitude: 51.1, locationName: 'Home' }]);
  }
  if (u.includes('/weight-service/')) return ok(opts.weight);
  return ok(u.includes('Zones') ? [] : { displayName: 'd' });
};
new Function('window', 'document', 'fetch', 'Blob', 'URL', 'Date', 'setTimeout', script)(win, doc, fetch_,
  class { constructor(p) { saved = JSON.parse(p[0]); } }, { createObjectURL: () => '' }, Now, (f) => setImmediate(f));
(async () => {
  while (win.__garminPull.status === 'running') await new Promise((r) => setImmediate(r));
  console.log(JSON.stringify({ status: win.__garminPull.status, saved, urls }));
})();
'''


@unittest.skipUnless(NODE, 'needs node')
class BrowserScript(unittest.TestCase):
    """garmin_pull.js itself, against a fake page."""

    def run_script(self, tz='UTC', **opts):
        opts = {'now': '2026-12-17T12:00:00Z', 'weight': {'dailyWeightSummaries': []}, **opts}
        js = garmin.script({k: '2026-12-10' for k in garmin.PLACEHOLDERS.values()})
        r = subprocess.run([NODE, '-e', HARNESS, json.dumps(opts)], input=js, capture_output=True, encoding='utf-8', check=True,
                           env={**os.environ, 'TZ': tz}, timeout=60)
        return json.loads(r.stdout)

    def test_today_is_the_local_date(self):
        urls = self.run_script(tz='Australia/Sydney', now='2026-12-17T21:00:00Z')['urls']   # 8 am on the 18th
        for path in ('/hrv-service/', '/wellness/daily/', '/sleep-service/', '/weight-service/', '/activities/search/'):
            self.assertIn('2026-12-18', next(u for u in urls if path in u))

    def test_a_partial_bundle_says_nothing_about_who_or_where(self):
        r = self.run_script(listFails=True)
        self.assertEqual((r['status'], r['saved']['activities']), ('error', [{'activityId': 1}]))
        self.assertTrue(r['saved']['meta']['activities_partial'])

    def test_weighins_are_complete_only_when_the_reply_is_understood(self):
        meta = self.run_script()['saved']['meta']
        self.assertEqual((meta['complete'], meta['activities_partial']), (['weight'], False))
        for reply in ({'weighIns': [{'weight': 70000}]}, {'dailyWeightSummaries': {}}, None,
                      {'dailyWeightSummaries': [{'day': '2026-12-12'}]}):
            self.assertEqual(self.run_script(weight=reply)['saved']['meta']['complete'], [], reply)
