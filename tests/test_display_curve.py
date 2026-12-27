"""Offline stage checks. Never contact the phone or modify battery state."""
import json
import unittest
from copy import deepcopy

from pulselab.display_curve import summarize_stage


def readings(count=20, watts=2.5):
    return [dict(t=i, power_w=watts) for i in range(count)]


class DisplayCurveTest(unittest.TestCase):
    def summarize(self, points, reason=''):
        original = deepcopy(points)
        result = summarize_stage(points)
        self.assertEqual(points, original)
        self.assertEqual(result['total'], len(points))
        self.assertEqual(result['discarded'], sorted(set(result['discarded'])))
        self.assertEqual(result['kept'] + len(result['discarded']), len(points))
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        if reason:
            self.assertIsNone(result['value'])
            self.assertIn(reason, result['reason'])
        else:
            self.assertGreater(result['value'], 0)
        return result

    def test_minimum_size(self):
        for n in [0, 1, 7]:
            self.summarize(readings(n), '不足')
        result = self.summarize(readings(8))
        self.assertEqual((result['value'], result['median'], result['mad']), (2.5, 2.5, 0))

    def test_zero_mad_allows_meter_rounding_and_removes_impulses(self):
        rows = readings()
        for i, v in [(0, 2.52), (5, None), (7, 12), (10, .32), (17, 2.54)]:
            rows[i]['power_w'] = v
        result = self.summarize(rows)
        self.assertEqual(result['discarded'], [5, 7, 10])
        self.assertEqual(result['value'], round(2.5 + .06 / 17, 5))

    def test_noisy_meter_mad(self):
        rows = readings()
        for i, p in enumerate(rows):
            p['power_w'] += (.05, -.05)[i % 2]
        rows[10]['power_w'] = 8
        result = self.summarize(rows)
        self.assertEqual(result['discarded'], [10])
        self.assertEqual(result['median'], 2.45)
        self.assertEqual(self.summarize(rows[:10])['mad'], .05)

    def test_minimum_coverage(self):
        rows = readings()
        for i in range(1, 19, 3):
            rows[i]['power_w'] = None
        self.assertEqual(self.summarize(rows)['kept'], 14)
        rows[-1]['power_w'] = None
        self.summarize(rows, '不足')

    def test_invalid_values(self):
        bad = [None, -1, 0, True, float('inf'), float('nan'), 10000, '2.5', {}]
        for key, vals in [('power_w', bad), ('t', [None, -1, True, float('nan')])]:
            for invalid in vals:
                with self.subTest(field=key, value=invalid):
                    rows = readings()
                    rows[8][key] = invalid
                    self.assertEqual(self.summarize(rows)['discarded'], [8])
        result = self.summarize([None, {}, 11, False], '不足')
        self.assertIsNone(result['median'])
        self.assertIsNone(result['mad'])

    def test_invalid_source(self):
        for key in ['charging', 'plugged', 'battery_simulated', 'battery_status', 'external_connected']:
            rows = readings()
            rows[7][key] = 2 if key == 'battery_status' else True
            self.summarize(rows, '供电')
        for key in ['active', 'is_foreground']:
            rows = readings()
            rows[6][key] = False
            self.summarize(rows, '前台')
        for key in ['active', 'charging', 'plugged', 'battery_status']:
            rows = readings()
            rows[4][key] = None
            self.summarize(rows, '前台' if key == 'active' else '供电')
        rows = readings()
        for i, key in enumerate(['simulated', 'stale', 'error']):
            rows[i * 2][key] = True
        self.assertEqual(self.summarize(rows)['discarded'], [0, 2, 4])

    def test_timing(self):
        rows = readings(13)
        for i, p in enumerate(rows):
            p['t'] = i // 2 + .01 * (i % 2)
        self.summarize(rows, '间隔')
        for scale in [.2, 2.2]:
            rows = readings()
            for p in rows:
                p['t'] *= scale
            self.summarize(rows, '间隔')
        for offset, reason in [(0, '倒序'), (-.5, '倒序'), (.01, '间隔')]:
            rows = readings()
            rows[8]['t'] = 7 + offset
            self.summarize(rows, reason)
        rows = readings()
        for p in rows[5:8]:
            p['power_w'] = None
        self.summarize(rows, '间隔')
        rows = readings()
        for i, p in enumerate(rows):
            p['t'] += .08 * (i % 5)
        self.summarize(rows)

    def test_transients(self):
        rows = readings()
        for p in rows[:3]:
            p['power_w'] += .4
        self.summarize(rows, '阶跃')
        for sign in [-1, 1]:
            rows = readings()
            for i, p in enumerate(rows):
                p['power_w'] += sign * i * .03
            self.summarize(rows, '漂移')
        rows = readings()
        for i, p in enumerate(rows):
            p['power_w'] += (-1 if i % 2 else 1) * .6
        self.summarize(rows, '波动')


if __name__ == '__main__':
    unittest.main()
