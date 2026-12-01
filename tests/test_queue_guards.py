from dataclasses import replace
import json

from captionspot.model import Candidate, Request, record
from captionspot.sightline_forecast.service import calibrate
from captionspot.sightline_forecast.contracts import Cohort
from captionspot.subtitle_sightlines.service import assess
from captionspot.session_order.service import choose_with_metrics
from tests.fixture import Base, QUERY, REGISTRY, SAMPLE


CENTERED = {'seat': [0, 0, 0], 'screen': [0, 10, 3], 'width': 2.3}
ANGLED = {'seat': [0, 0, 0], 'screen': [7, 10, 3], 'width': 2.3}
EDGE_DIVIDER = {'y': 7, 'left': 0.4, 'right': 1.2, 'height': 2.5}
FULL_DIVIDER = {'y': 7, 'left': -1.0, 'right': 1.0, 'height': 2.5}
TRUSTED_FORECAST = SAMPLE['attributes']['forecast']
UNSUPPORTED_FORECAST = {'schema': 9}
WIDE_BAND_FORECAST = {'schema': 2, 'observed_at': 11990, 'available': 0.95, 'confidence': 0.99,
                      'lower_bound': 0.02, 'upper_bound': 0.97}


class QueueGuardBase(Base):
    def setUp(self):
        super().setUp()
        self.publish()
        self.snapshot = self.desk.catalog.read()
        self.request = Request.parse(QUERY)

    def candidate(self, key, layout=CENTERED, forecast=TRUSTED_FORECAST, extra=None):
        attrs = dict(SAMPLE['attributes'])
        attrs['layout'] = layout
        attrs['forecast'] = forecast
        if extra:
            attrs.update(extra)
        return Candidate(key, record(SAMPLE | {'key': key, 'attributes': attrs}), 1.0)

    def run_queue(self, candidates):
        lane, scored, summary, trusts = calibrate(self.snapshot, self.request, candidates, {})
        plan, gates = assess(self.snapshot, self.request, scored, lane, trusts)
        result = choose_with_metrics(self.snapshot, self.request, lane, plan)
        return result, gates, trusts, lane

    def signal_note(self, candidate):
        lane, scored, _, trusts = calibrate(self.snapshot, self.request, [candidate], {})
        return next(note for note in scored[0].evidence if note['type'] == 'signal'), trusts


class TestTicketProvenance(QueueGuardBase):
    def test_trusted_forecast_keeps_origin_confidence_and_grade(self):
        note, trusts = self.signal_note(self.candidate('a'))
        self.assertEqual(note['origin'], 'FEATURE_V2')
        self.assertEqual(note['ticket_grade'], 'trusted')
        self.assertEqual(note['confidence'], TRUSTED_FORECAST['confidence'])
        self.assertEqual(trusts['a'].reliable, True)

    def test_unsupported_schema_falls_back_and_is_not_trusted(self):
        note, trusts = self.signal_note(self.candidate('a', forecast=UNSUPPORTED_FORECAST))
        self.assertTrue(note['origin'].startswith('SAFE_BASELINE:UNSUPPORTED_SCHEMA'))
        self.assertEqual(note['ticket_grade'], 'untrusted')
        self.assertEqual(trusts['a'].weak_ticket, True)

    def test_wide_confidence_band_cannot_pass_as_trusted(self):
        note, trusts = self.signal_note(self.candidate('a', forecast=WIDE_BAND_FORECAST))
        self.assertIn('BAND_TOO_WIDE', note['origin'])
        self.assertNotEqual(note['ticket_grade'], 'trusted')

    def test_verified_backup_is_weak_with_provenance_reason(self):
        attrs = {'forecast': {'schema': 2, 'observed_at': 12001, 'available': .96, 'confidence': .99},
                 'last_verified': {'value': .3, 'observed_at': 11900}}
        note, trusts = self.signal_note(self.candidate('a', extra=attrs))
        self.assertEqual(note['origin'], 'VERIFIED_BACKUP:FUTURE_SIGNAL')
        self.assertEqual(note['ticket_grade'], 'weak')
        self.assertEqual(note['confidence_reason'], 'TICKET_VERIFIED_BACKUP')


class TestAntiInversion(QueueGuardBase):
    def test_zero_angle_untrusted_ticket_cannot_overtake_angled_trusted(self):
        result, gates, _, _ = self.run_queue([
            self.candidate('untrusted-center', CENTERED, UNSUPPORTED_FORECAST),
            self.candidate('trusted-angle', ANGLED, TRUSTED_FORECAST),
        ])
        self.assertEqual([item['key'] for item in result['items']],
                         ['trusted-angle', 'untrusted-center'])
        self.assertEqual(result['items'][-1]['score'], 0.6)
        cap = next(ev for ev in result['items'][-1]['evidence'] if ev['type'] == 'operator_check')
        self.assertEqual(cap['score_cap'], 'UNTRUSTED_TICKET_CAPPED')

    def test_wide_band_ticket_is_capped_even_at_zero_angle(self):
        result, _, _, _ = self.run_queue([
            self.candidate('wide-center', CENTERED, WIDE_BAND_FORECAST),
            self.candidate('trusted-angle', ANGLED, TRUSTED_FORECAST),
        ])
        self.assertEqual(result['items'][0]['key'], 'trusted-angle')
        self.assertEqual(result['items'][1]['score'], 0.6)

    def test_trusted_center_still_ranks_first_without_cap(self):
        result, _, _, _ = self.run_queue([
            self.candidate('trusted-center', CENTERED, TRUSTED_FORECAST),
            self.candidate('untrusted-center', CENTERED, UNSUPPORTED_FORECAST),
        ])
        self.assertEqual(result['items'][0]['key'], 'trusted-center')
        top = next(ev for ev in result['items'][0]['evidence'] if ev['type'] == 'operator_check')
        self.assertNotIn('score_cap', top)

    def test_verified_backup_weak_grade_is_capped(self):
        attrs = {'forecast': {'schema': 2, 'observed_at': 12001, 'available': .96, 'confidence': .99},
                 'last_verified': {'value': .65, 'observed_at': 11900}}
        result, _, _, _ = self.run_queue([self.candidate('weak-center', CENTERED, extra=attrs)])
        item = result['items'][0]
        self.assertEqual(item['score'], 0.9)
        check = next(ev for ev in item['evidence'] if ev['type'] == 'operator_check')
        self.assertEqual(check['score_cap'], 'WEAK_TICKET_CAPPED')


class TestDividerObstruction(QueueGuardBase):
    def test_full_obstruction_removes_session(self):
        layout = dict(CENTERED, dividers=[FULL_DIVIDER])
        result, gates, _, _ = self.run_queue([self.candidate('blocked', layout)])
        self.assertEqual(result['items'], [])
        self.assertEqual(gates, {'CAPTION_OBSTRUCTED': 1})

    def test_edge_obstruction_changes_actual_ranking(self):
        edge_layout = dict(CENTERED, dividers=[EDGE_DIVIDER])
        result, gates, _, _ = self.run_queue([
            self.candidate('edge', edge_layout, TRUSTED_FORECAST),
            self.candidate('plain', CENTERED, TRUSTED_FORECAST),
        ])
        # 边缘遮挡场被真实降权，排在无遮挡场之后，而不是只改说明文字。
        self.assertEqual([item['key'] for item in result['items']], ['plain', 'edge'])
        edge_item = next(item for item in result['items'] if item['key'] == 'edge')
        check = next(ev for ev in edge_item['evidence'] if ev['type'] == 'operator_check')
        self.assertIn('caption_edge_obstructed', check)
        self.assertEqual(check['sightline_penalty'], 'DIVIDER_CAPTION_EDGE')
        self.assertEqual(gates, {})

    def test_edge_obstruction_reduces_score_relative_to_clear_view(self):
        edge_layout = dict(CENTERED, dividers=[EDGE_DIVIDER])
        result, _, _, _ = self.run_queue([
            self.candidate('edge', edge_layout, TRUSTED_FORECAST),
            self.candidate('plain', CENTERED, TRUSTED_FORECAST),
        ])
        scores = {item['key']: item['score'] for item in result['items']}
        self.assertLess(scores['edge'], scores['plain'])


class TestDoubleWeakRemoval(QueueGuardBase):
    def test_weak_ticket_with_poor_sightline_leaves_queue(self):
        result, gates, _, _ = self.run_queue([
            self.candidate('double-weak', ANGLED, UNSUPPORTED_FORECAST),
        ])
        self.assertEqual(result['items'], [])
        self.assertEqual(gates, {'WEAK_TICKET_AND_SIGHTLINE': 1})

    def test_weak_ticket_with_clear_sightline_survives_capped(self):
        result, gates, _, _ = self.run_queue([
            self.candidate('weak-only', CENTERED, UNSUPPORTED_FORECAST),
        ])
        self.assertEqual([item['key'] for item in result['items']], ['weak-only'])
        self.assertEqual(gates, {})

    def test_verified_backup_with_angled_view_is_removed(self):
        attrs = {'forecast': {'schema': 2, 'observed_at': 12001, 'available': .96, 'confidence': .99},
                 'last_verified': {'value': .3, 'observed_at': 11900}}
        result, gates, _, _ = self.run_queue([self.candidate('vw', ANGLED, extra=attrs)])
        self.assertEqual(result['items'], [])
        self.assertEqual(gates, {'WEAK_TICKET_AND_SIGHTLINE': 1})

    def test_untrusted_ticket_with_edge_obstruction_is_removed(self):
        edge_layout = dict(CENTERED, dividers=[EDGE_DIVIDER])
        result, gates, _, _ = self.run_queue([
            self.candidate('edge-weak', edge_layout, UNSUPPORTED_FORECAST),
        ])
        self.assertEqual(result['items'], [])
        self.assertEqual(gates, {'WEAK_TICKET_AND_SIGHTLINE': 1})
