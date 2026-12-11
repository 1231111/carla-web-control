from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.infrastructure.carla import manual_traffic_review
from backend.infrastructure.carla.manual_traffic_review import ManualTrafficMonitor, Sample, StopLine, TrafficReview
from backend.infrastructure.carla.manual_turn_policy import TurnPolicy


LEFT = (22, 0, 1)
RIGHT = (22, 0, 2)
LEFT_EXIT = (6, 0, 1)
RIGHT_EXIT = (7, 0, -1)
JUNCTION_LANE = (100, 0, 1)
POLICY = TurnPolicy('fixture', 'digest', 23, {LEFT: 'left', RIGHT: 'right'},
                    frozenset({LEFT_EXIT}), frozenset({RIGHT_EXIT}), frozenset({(LEFT, 'left')}))


def sample(frame, x, *, lane=LEFT, y=0., yaw=0., junction=None, red=True):
    return Sample(frame, frame * .05, x, y, 0., yaw, lane, junction, frozenset({13}) if red else frozenset())


class ManualTrafficReviewTests(unittest.TestCase):
    def setUp(self):
        self.review = TrafficReview('42', 27, 'session', POLICY)
        actor = SimpleNamespace(id=13)
        self.lines = (StopLine(LEFT, 0., 0., 0., 1., 0., 3.5, actor),
                      StopLine(RIGHT, 0., 3.5, 0., 1., 0., 3.5, actor))

    def test_native_red_crossing_waits_for_governed_movement(self):
        self.review.update(sample(10, -.3), self.lines)
        event, = self.review.update(sample(11, .1), self.lines)
        self.assertEqual((event['kind'], event['status'], event['signalId'], event['previousFrame']),
                         ('red-stop-line', 'review-required', 13, 10))
        self.review.update(sample(12, .5, lane=JUNCTION_LANE, junction=23), self.lines)
        confirmed, = self.review.update(sample(13, 1., lane=LEFT_EXIT, yaw=-90.), self.lines)
        self.assertEqual((confirmed['id'], confirmed['status'], confirmed['exitFrame']), (event['id'], 'confirmed', 13))
        self.assertEqual(self.review.covered, 1)
        self.assertEqual(len(self.review.events), 1)
        self.assertEqual(self.review.counts, {'confirmed': 1, 'reviewRequired': 0})

    def test_left_lane_right_exit_is_confirmed_with_no_rule_for_red_right(self):
        self.review.update(sample(10, -.2), self.lines)
        red, = self.review.update(sample(11, .2), self.lines)
        self.review.update(sample(12, .6, lane=JUNCTION_LANE, junction=23), self.lines)
        wrong, = self.review.update(sample(13, 1., lane=RIGHT_EXIT, yaw=90.), self.lines)
        self.assertEqual((wrong['kind'], wrong['status'], wrong['allowed'], wrong['movement']),
                         ('wrong-turn', 'confirmed', 'left', 'right'))
        self.assertEqual(self.review.events[red['id']]['status'], 'review-required')

    def test_right_lane_right_exit_yields_only_pending_red_evidence(self):
        self.review.update(sample(10, -.2, lane=RIGHT, y=3.5), self.lines)
        red, = self.review.update(sample(11, .2, lane=RIGHT, y=3.5), self.lines)
        self.review.update(sample(12, .6, lane=JUNCTION_LANE, junction=23), self.lines)
        self.assertEqual(self.review.update(sample(13, 1., lane=RIGHT_EXIT, yaw=90.), self.lines), [])
        self.assertEqual(self.review.events[red['id']]['status'], 'review-required')

    def test_discontinuous_green_beyond_lane_and_reverse_do_not_claim_red(self):
        cases = [(sample(10, -.5), sample(12, .2)), (sample(10, -.5), sample(11, .2, red=False)),
                 (sample(10, -.5, y=5), sample(11, .2, y=5)), (sample(10, .5), sample(11, -.2)),
                 (sample(10, -.5, yaw=180), sample(11, .2, yaw=180))]
        for previous, current in cases:
            with self.subTest(previous=previous, current=current):
                self.review.break_observation()
                self.review.update(previous, self.lines)
                self.assertEqual(self.review.update(current, self.lines), [])
        self.assertEqual(self.review.events, {})

    def test_reverse_motion_or_large_position_jump_cancels_the_turn(self):
        for invalid in (sample(13, .2, lane=JUNCTION_LANE, junction=23),
                        sample(13, 6., lane=JUNCTION_LANE, junction=23)):
            with self.subTest(invalid=invalid):
                self.review.break_observation()
                self.review.update(sample(10, -.3, red=False), self.lines)
                self.review.update(sample(11, .1, red=False), self.lines)
                self.review.update(sample(12, .5, lane=JUNCTION_LANE, junction=23), self.lines)
                self.assertEqual(self.review.update(invalid, self.lines), [])
                self.assertEqual(self.review.update(sample(14, 1., lane=RIGHT_EXIT, yaw=90.), self.lines), [])
        self.assertEqual(self.review.covered, 0)

    def test_limited_recent_event_history_does_not_undercount_a_session(self):
        for index in range(129):
            frame = index * 3
            self.review.break_observation()
            self.review.update(sample(frame, -.3), self.lines)
            self.review.update(sample(frame + 1, .1), self.lines)
        self.assertEqual(len(self.review.events), 128)
        self.assertEqual(self.review.counts, {'confirmed': 0, 'reviewRequired': 129})

    def test_unverified_map_or_broken_trajectory_never_infers_wrong_turn(self):
        self.review.policy = None
        self.review.update(sample(10, -.3), self.lines)
        self.review.update(sample(11, .1), self.lines)
        self.review.update(sample(12, .5, lane=JUNCTION_LANE, junction=23), self.lines)
        self.assertEqual(self.review.update(sample(13, 1., lane=RIGHT_EXIT, yaw=90.), self.lines), [])
        self.assertEqual([row['status'] for row in self.review.events.values()], ['review-required'])

    def test_short_native_lane_gap_requires_reacquiring_the_same_junction(self):
        self.review.update(sample(10, -.3, red=False), self.lines)
        self.review.update(sample(11, .1, red=False), self.lines)
        self.review.update(sample(12, .5, lane=JUNCTION_LANE, junction=23), self.lines)
        for frame, x in ((13, .7), (14, .9), (15, 1.1)):
            self.assertEqual(self.review.update(sample(frame, x, lane=None), self.lines), [])
            self.assertFalse(self.review.observing)
        self.review.update(sample(16, 1.3, lane=(33, 0, 1), junction=23), self.lines)
        self.assertTrue(self.review.observing)
        wrong, = self.review.update(sample(17, 1.5, lane=RIGHT_EXIT, yaw=90.), self.lines)
        self.assertEqual((wrong['kind'], wrong['entryFrame'], wrong['frame']), ('wrong-turn', 11, 17))

    def test_movement_across_unsupported_gaps_is_unscored(self):
        cases = {
            'missing-frame': (sample(14, 1., lane=None), sample(15, 1.3, lane=JUNCTION_LANE, junction=23)),
            'long-gap': (*[sample(frame, 1., lane=None) for frame in range(13, 18)],
                         sample(18, 1.3, lane=JUNCTION_LANE, junction=23)),
            'wide-gap': (sample(13, 2.6, lane=None), sample(14, 1.3, lane=JUNCTION_LANE, junction=23)),
            'other-junction': (sample(13, 1., lane=None), sample(14, 1.3, lane=JUNCTION_LANE, junction=35)),
            'exit-after-gap': (sample(13, 1., lane=None), sample(14, 1.3, lane=RIGHT_EXIT, yaw=90.)),
            'unsupported-exit': (sample(13, 1., lane=None), sample(14, 1.3, lane=JUNCTION_LANE, junction=23),
                                 sample(15, 1.5, lane=(26, 0, 1), yaw=90.)),
        }
        for case, frames in cases.items():
            with self.subTest(case=case):
                self.review.break_observation()
                self.review.update(sample(10, -.3, red=False), self.lines)
                self.review.update(sample(11, .1, red=False), self.lines)
                self.review.update(sample(12, .5, lane=JUNCTION_LANE, junction=23), self.lines)
                for row in frames:
                    self.assertEqual(self.review.update(row, self.lines), [])
                self.assertEqual(self.review.update(sample(20, 1.6, lane=RIGHT_EXIT, yaw=90.), self.lines), [])
                self.assertEqual(self.review.covered, 0)
        self.assertEqual(self.review.events, {})

    def test_unmapped_samples_cannot_supply_a_stop_line_crossing(self):
        self.review.update(sample(10, -.3), self.lines)
        self.review.update(sample(11, .1, lane=None), self.lines)
        self.review.update(sample(12, .5, lane=JUNCTION_LANE, junction=23), self.lines)
        self.review.update(sample(13, 1., lane=RIGHT_EXIT, yaw=90.), self.lines)
        self.assertEqual(self.review.events, {})
        self.assertEqual(self.review.covered, 0)


class ManualTrafficMonitorTests(unittest.TestCase):
    def test_completed_session_readback_and_source_replacement(self):
        native_map = object()
        world = SimpleNamespace(id=42, get_map=lambda: native_map, wait_for_tick=lambda _: object())
        source = [world, SimpleNamespace(id=27), object()]
        session = ['first-session']
        published = []
        lines = (StopLine(LEFT, 0., 0., 0., 1., 0., 3.5, SimpleNamespace(id=13)),)
        monitor = ManualTrafficMonitor(lambda: tuple(source), lambda: session[0], published.append)
        with (patch.object(manual_traffic_review, 'load_turn_policy', return_value=POLICY),
              patch.object(manual_traffic_review, 'read_stop_lines', return_value=lines),
              patch.object(manual_traffic_review, 'read_sample', side_effect=[sample(10, -.3), sample(11, .1),
                           sample(12, .5, lane=JUNCTION_LANE, junction=23),
                           sample(13, 1., lane=LEFT_EXIT, yaw=-90.), sample(14, 1.)])):
            for _ in range(4):
                monitor._poll()
            self.assertEqual([row['status'] for row in published], ['review-required', 'confirmed'])
            self.assertEqual(monitor.snapshot()['counts'], {'confirmed': 1, 'reviewRequired': 0})
            session[0] = None
            monitor._poll()
            self.assertEqual(monitor.snapshot()['events'], [published[-1]])
            self.assertEqual(monitor.snapshot()['coverage'], 'inactive')
            session[0] = 'other-session'
            self.assertEqual(monitor.snapshot()['events'], [])
            monitor._poll()
            self.assertEqual(monitor.snapshot()['sessionId'], 'other-session')
            source[1] = SimpleNamespace(id=29)
            self.assertEqual(monitor.snapshot()['events'], [])
            self.assertEqual(monitor.snapshot()['coverage'], 'unavailable')
