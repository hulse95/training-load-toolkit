"""The table of what each plan operation takes (ops/plan_fields.py, ADR 0108) against everything that has to agree with it."""
import os, re, unittest
from datetime import date
from unittest import mock

from tests.helpers import CONFIG, TempRoot
from trainingload.assist import catalogue
from trainingload.cli import tl
from trainingload.ops import commands, plan as op_plan, plan_fields

PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'trainingload', 'dashboard', 'page', 'js')


class Asked(dict):
    """A request that notes which fields are read."""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.read = set()

    def get(self, k, default=None):
        self.read.add(k)
        return super().get(k, default)

    def __getitem__(self, k):
        self.read.add(k)
        return super().__getitem__(k)

    def __contains__(self, k):
        self.read.add(k)
        return super().__contains__(k)


# requests that between them reach every field an operation reads
REQUESTS = {
    'plan.move': [dict(date='2026-03-10', to_date='2026-03-11')], 'plan.skip': [dict(date='2026-03-10')],
    'plan.add': [dict(date='2026-03-10', hours=1)], 'plan.edit': [dict(date='2026-03-10')],
    'plan.new': [dict(goal='race', race={'name': 'X'}), dict(goal='ftp', goal_value=300, end='2026-06-01'), dict(event_id='ev-1')],
}
WRITES = {'plan.archive': 'archive', 'plan.restore': 'restore', 'plan.delete': 'delete'}


class Table(unittest.TestCase):
    def test_every_plan_operation_is_in_it(self):
        self.assertEqual({n for n in commands.OPS if n.startswith('plan.')}, set(plan_fields.OPERATIONS))

    def test_it_lists_what_each_operation_reads(self):
        """A field read but not listed would reach no front-end; one listed but not read would do nothing."""
        names = ('adapt', 'move', 'skip', 'add', 'edit', 'undo', 'new', 'set_settings', 'set_availability', 'set_week', 'tests', 'rebuild',
                 'end', 'goal_event', 'week_availability')
        with TempRoot(CONFIG) as t, mock.patch.multiple(op_plan, **{n: mock.Mock() for n in names}), \
                mock.patch.multiple(commands.op_plans, **{n: mock.Mock() for n in WRITES.values()}):
            for name, op in plan_fields.OPERATIONS.items():
                read = set()
                for q in REQUESTS.get(name, [{}]):
                    q = Asked(q)
                    commands.OPS[name](t.paths, q, False, date(2026, 3, 9))
                    read |= q.read
                with self.subTest(op=name):
                    self.assertEqual(read, {f.name for f in op.fields})

    def test_required_fields_are_offered(self):
        for name, op in plan_fields.OPERATIONS.items():
            with self.subTest(op=name):
                self.assertLessEqual(set(op.required), set(op.params()))

    def test_every_option_is_taken_by_an_action_and_the_reverse(self):
        used = set().union(*plan_fields.takes().values())
        self.assertEqual({o.dest for o in plan_fields.OPTIONS}, used)

    def test_a_choice_is_the_same_on_the_command_line_and_for_assistants(self):
        options = {o.dest: o.more['choices'] for o in plan_fields.OPTIONS if 'choices' in o.more}
        checked = set()
        for op in plan_fields.OPERATIONS.values():
            for f in op.fields:
                if 'enum' in f.schema and f.options[0] in options:
                    self.assertEqual(f.schema['enum'], list(options[f.options[0]]), f.name)
                    checked.add(f.options[0])
        self.assertEqual(checked, set(options))

    def test_the_front_ends_use_it(self):
        self.assertEqual(tl.TAKES['plan'], plan_fields.takes())
        self.assertEqual(catalogue.BY_NAME['propose_new_plan'].params, plan_fields.OPERATIONS['plan.new'].params())


class Page(unittest.TestCase):
    """The page's scripts type the choices out, with their labels: they have to be the table's."""
    def values(self, script, start):
        """The first item of each [value, label, ...] in the list of lists that follows `start`, once for each place it is found."""
        with open(os.path.join(PAGE, script), encoding='utf-8') as f:
            text = f.read()
        found = [re.findall(r"\[\s*'([^']*)'", m.group(1)) for m in re.finditer(start + r"\s*\[((?:\s*\[[^\[\]]*\],?)+)\s*\]", text)]
        self.assertTrue(found, f'{script}: nothing like {start}')
        return found

    def test_the_choices_on_the_page(self):
        select = lambda name: r"name: '" + name + r"',[^\n]*?options:"
        for script, start, want in (
                ('plan_builder.js', 'const PB_APPROACH =', plan_fields.APPROACHES), ('plan_builder.js', "pbChoice\\('pb-eq',", plan_fields.EQUIPMENT),
                ('plan_builder.js', "pbChoice\\('pb-st',", plan_fields.STRENGTH), ('changes.js', 'const STAGES =', plan_fields.STAGES),
                ('changes.js', select('approach'), plan_fields.APPROACHES), ('changes.js', select('equipment'), plan_fields.EQUIPMENT),
                ('changes.js', select('strength'), plan_fields.STRENGTH)):
            for got in self.values(script, start):
                with self.subTest(script=script, start=start):
                    self.assertEqual(sorted(got), sorted(want))
        for script, name in (('plan_builder.js', 'PB_DAYS'), ('your_time.js', 'YT_DAYS'), ('calendar.js', 'DOW')):
            with open(os.path.join(PAGE, script), encoding='utf-8') as f:
                m = re.search(rf'const {name} = \[(.*?)\]', f.read())
            self.assertEqual(re.findall(r"'(\w+)'", m.group(1)), list(plan_fields.DAYS), script)


if __name__ == '__main__':
    unittest.main()
