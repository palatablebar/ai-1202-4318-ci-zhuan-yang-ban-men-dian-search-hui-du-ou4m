from tilecanary.desk import Desk, principal
from tilecanary.primitives import Problem
from tilecanary.version_switch.service import stored, shown_versions
from tests import Workspace


def listing(key, *, revision=1, cohort='stable', build='v1', label=None, tags=None):
    return {
        'audience': ['reader', 'reviewer'],
        'body': '瓷砖样板哑光柜按旧展示顺序提供可试铺的位置。',
        'closes': 1796205600,
        'fields': {
            'build': build,
            'cohort': cohort,
            'counter_only': False,
            'finish': 'matte',
            'quality_floor': 0.55,
            'sample_min': 2,
            'store': 'north',
        },
        'group': 'north',
        'key': key,
        'label': label or f'哑光样板{key}',
        'market': 'showroom',
        'opens': 1796173200,
        'revision': revision,
        'tags': list(tags or ['瓷砖', '样板']),
    }


class TestFollowUpPaging(Workspace):
    def catalog(self, keys):
        feed = {'batch': 'page-shipment', 'rows': [listing(key) for key in keys]}
        aliases = self.case['aliases']
        self.desk.stage(feed)
        self.desk.release({'batch': feed['batch'], 'expected': 0,
                           'aliases': aliases, 'at': self.at})
        return feed

    def ask(self, request, *, follows=None, query='查 素面板', limit=2):
        message = {'at': self.at, 'request': request,
                   'query': '还有呢' if follows is not None else query,
                   'facts': {**self.case['normal']['facts']}, 'limit': limit}
        if follows is not None:
            message['follows'] = follows
        return self.desk.lookup(message, self.reader)

    def keys(self, receipt):
        return [row['key'] for row in receipt['rows']]

    def versions(self, receipt):
        return [(row['key'], row['revision']) for row in receipt['rows']]

    def test_followup_returns_only_unshown_versions_without_repeating_slots(self):
        self.catalog([f'tile-{index}' for index in range(6)])
        first = self.ask('page-0')
        self.assertEqual(self.keys(first), ['tile-0', 'tile-1'])
        second = self.ask('page-1', follows='page-0')
        self.assertEqual(self.keys(second), ['tile-2', 'tile-3'])
        self.assertTrue(second['query']['follows_context'])
        self.assertEqual(second['conversation'],
                         {'follows': 'page-0', 'shown_versions': 2, 'returned_new': 2})
        third = self.ask('page-2', follows='page-1')
        self.assertEqual(self.keys(third), ['tile-4', 'tile-5'])
        # No swatch version is rendered twice across the conversation.
        rendered = self.versions(first) + self.versions(second) + self.versions(third)
        self.assertEqual(len(rendered), len(set(rendered)))

    def test_followup_with_no_new_version_is_empty_but_still_reconciles(self):
        self.catalog(['tile-0', 'tile-1'])
        first = self.ask('page-0')
        second = self.ask('page-1', follows='page-0')
        self.assertEqual(second['status'], 'insufficient_evidence')
        self.assertEqual(second['rows'], [])
        self.assertEqual(second['metrics']['rendered'], 0)
        self.assertEqual(second['metrics']['already_shown'], 2)
        self.assertEqual(second['metrics']['considered'],
                         second['metrics']['eligible'] + second['metrics']['withheld'])

    def test_republished_revision_is_a_new_trial_lay_version(self):
        # The same record re-published at a new revision counts as a new version:
        # it is not hidden merely because its key appeared before.
        keys = ['tile-0', 'tile-1', 'tile-2', 'tile-3']
        feed = self.catalog(keys)
        first = self.ask('page-0')
        self.assertEqual(self.keys(first), ['tile-0', 'tile-1'])
        revision = listing('tile-0', revision=2, label='哑光样板tile-0换版')
        delta = {'batch': 're-cut', 'rows': [revision]}
        self.desk.stage(delta)
        self.desk.release({'expected': 1, 'batch': delta['batch'],
                           'aliases': self.case['aliases'], 'at': self.at + 60})
        follow = self.ask('page-1', follows='page-0')
        # tile-0 revision 2 is a new version and appears; tile-0 revision 1 does not.
        self.assertIn(('tile-0', 2), self.versions(follow))
        self.assertNotIn(('tile-0', 1), self.versions(follow))
        # The new version is ranked by score among unseen versions, not force-first.
        self.assertEqual(self.keys(follow), ['tile-0', 'tile-2'])

    def test_budget_truncation_still_lets_later_qualified_versions_fill_followup(self):
        # More eligible versions than any single recall lane would keep under the
        # base budget (limit 2 -> base cap 16). Follow-ups must widen the budget.
        keys = [f'tile-{index:02d}' for index in range(20)]
        self.catalog(keys)
        first = self.ask('page-0', limit=4)
        self.assertEqual(len(first['rows']), 4)
        seen = set(self.versions(first))
        for page, start in ((1, 4), (2, 8), (3, 12), (4, 16)):
            receipt = self.ask(f'page-{page}', follows=f'page-{page-1}', limit=4)
            batch = self.versions(receipt)
            self.assertEqual(len(batch), 4)
            self.assertFalse(seen.intersection(batch))
            seen.update(batch)
        self.assertEqual(len(seen), 20)

    def test_withdrawn_listing_is_invalid_inside_followup_chain(self):
        keys = ['tile-0', 'tile-1', 'tile-2', 'tile-3']
        self.catalog(keys)
        first = self.ask('page-0')
        self.assertEqual(self.keys(first), ['tile-0', 'tile-1'])
        delta = {'batch': 'pull-back', 'rows': [
            {'key': 'tile-2', 'revision': 2, 'withdraw': True}]}
        self.desk.stage(delta)
        self.desk.release({'expected': 1, 'batch': delta['batch'],
                           'aliases': self.case['aliases'], 'at': self.at + 60})
        second = self.ask('page-1', follows='page-0')
        self.assertEqual(self.keys(second), ['tile-3'])
        self.assertNotIn('tile-2', self.keys(second))

    def test_chain_walk_collects_every_ancestor_receipt(self):
        self.catalog([f'tile-{index}' for index in range(8)])
        self.ask('page-0', limit=2)
        self.ask('page-1', follows='page-0', limit=2)
        self.ask('page-2', follows='page-1', limit=2)
        owner = ':'.join((self.reader.market, self.reader.role, self.reader.name))
        with self.desk.store.transaction() as conn:
            # The argument is the parent named by the new request's `follows`.
            shown = shown_versions(conn, owner, 'page-1')
        self.assertEqual(shown, frozenset((f'tile-{index}', 1) for index in range(4)))
        # Pointing at the root only yields the versions on that root receipt.
        with self.desk.store.transaction() as conn:
            from_root = shown_versions(conn, owner, 'page-0')
        self.assertEqual(from_root, frozenset((f'tile-{index}', 1) for index in range(2)))

    def test_unknown_followup_chain_request_is_rejected(self):
        self.catalog(['tile-0'])
        with self.assertRaisesRegex(Problem, 'UNKNOWN_PREVIOUS_REQUEST'):
            self.ask('orphan', follows='missing-request')

    def test_followup_chain_is_scoped_to_its_owner(self):
        self.catalog(['tile-0', 'tile-1', 'tile-2'])
        self.ask('page-0')
        other = principal('reader', 'another-reader')
        message = {'at': self.at, 'request': 'private', 'query': '还有呢',
                   'follows': 'page-0', 'facts': {**self.case['normal']['facts']}, 'limit': 2}
        with self.assertRaisesRegex(Problem, 'UNKNOWN_PREVIOUS_REQUEST'):
            self.desk.lookup(message, other)

    def test_follows_link_is_persisted_on_the_receipt(self):
        self.catalog(['tile-0', 'tile-1', 'tile-2'])
        self.ask('page-0')
        self.ask('page-1', follows='page-0')
        owner = ':'.join((self.reader.market, self.reader.role, self.reader.name))
        with self.desk.store.transaction() as conn:
            parent = stored(conn, owner, 'page-0')
            child = stored(conn, owner, 'page-1')
        self.assertIsNone(parent['follows'])
        self.assertEqual(child['follows'], 'page-0')

    def test_retry_keeps_followup_pagination_after_access_narrowing(self):
        self.catalog(['tile-0', 'tile-1', 'tile-2', 'tile-3'])
        first = self.ask('page-0')
        target = first['rows'][0]['key']
        self.desk.update({'event': 'access-narrowed', 'kind': 'access', 'target': target,
                          'revision': 1, 'at': self.at, 'data': {'roles': ['reviewer']}})
        second = self.ask('page-1', follows='page-0')
        rendered = self.keys(first) + self.keys(second)
        self.assertNotIn(target, self.keys(second))
        self.assertEqual(len(rendered), len(set(rendered)))
