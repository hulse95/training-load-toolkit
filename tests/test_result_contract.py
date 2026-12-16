"""The operations' result contract (ops/__init__.py, ADR 0034): what every front-end can rely on, checked on each
call and published to assistants as an output schema."""
import unittest
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload import ops
from trainingload.assist import catalogue, formats
from trainingload.ops import commands
from trainingload.platform.errors import ToolkitError


class Contract(unittest.TestCase):
    def test_a_result_made_by_result_conforms(self):
        self.assertEqual(ops.problems(ops.result('x.y', 'Does x.', changes=[{'a': 1}], warnings=['w'])), [])
        self.assertEqual(ops.problems(ops.result('x.y', 'Did x.', applied=True, written=['f'], follow_up=['analyse'])), [])

    def test_what_breaks_it(self):
        good = ops.result('x.y', 'Does x.')
        self.assertEqual(ops.problems(dict(good, changes='a change')), ['changes: expected array, got str'])
        self.assertEqual(ops.problems({k: v for k, v in good.items() if k != 'summary'}), ['summary: missing'])
        self.assertEqual(ops.problems(dict(good, warnings=[{'w': 1}])), ["warnings: unexpected items [{'w': 1}]"])
        self.assertEqual(ops.problems(dict(good, follow_up=['analyse'])), ['follow_up: only once applied'])
        self.assertEqual(ops.problems(dict(good, applied=True, follow_up=['reboot'])), ["follow_up: unexpected items ['reboot']"])

    def test_every_call_is_checked(self):
        bad = lambda paths, q, apply, today: dict(ops.result('x.y', 'Does x.'), changes=None)
        with TempRoot(CONFIG) as t, mock.patch.dict(commands.OPS, {'x.y': bad}):
            with self.assertRaisesRegex(ToolkitError, 'x.y returned a result that breaks the contract: changes'):
                commands.call(t.paths, 'x.y', {})

    def test_assistants_are_told_the_shape(self):
        defs = {d['name']: d for d in map(formats.mcp, catalogue.TOOLS)}
        self.assertNotIn('outputSchema', defs['get_today'])
        self.assertEqual(defs['propose_add_event']['outputSchema']['anyOf'][0], ops.RESULT_SCHEMA)
        with TempRoot(CONFIG) as t:
            ai = catalogue.Assistant(t.paths, may_apply=True)
            r, err = ai.call('propose_add_event', {'name': 'Fondo', 'start': '2027-04-17', 'type': 'race'})
            self.assertFalse(err)
            self.assertEqual(ops.problems(r), [])
            r, err = ai.call('apply_change', {'change_id': r['change_id']})
            self.assertEqual((ops.problems(r), r['applied'], r['follow_up']), ([], True, ['analyse']))


if __name__ == '__main__':
    unittest.main()
