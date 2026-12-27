#!/usr/bin/env python3
"""Verify the actual generated card with the shared-pool offline fixtures."""
from pathlib import Path
import importlib.util
import json
import unittest

spec = importlib.util.spec_from_file_location('pool',Path(__file__).with_name('hermes-joint-quota.py'))
pool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pool)


class Reasons(unittest.TestCase):
    setUp = pool.JointTests.setUp
    inputs = pool.JointTests.inputs
    publish = pool.JointTests.publish
    pair = pool.JointTests.pair
    cli = pool.JointTests.cli
    consumer = pool.JointTests.consumer

    def test_static_reasons_only_for_fresh_joined_quota(self):
        self.publish(); self.cli(*pool.FLAGS)
        for _ in range(3):
            record = self.pair(2,2)
        provider = json.loads((self.quota/('codex-hermes-'+pool.A+'.json')).read_text())
        source = pool.ui.source_fixture.make_source(self.root/'native','limits')
        staged = pool.ui.stager.render(source,'fixture.calibration')
        self.main, self.panel = staged['Main.qml'], staged['Panel.qml']
        result = self.consumer(record,provider,self.time)
        self.assertIn('cannot separate login usage',result['text'])
        self.assertNotIn('≈',result['text'])
        self.assertNotIn('cannot separate',self.consumer(record,provider,self.time+121)['text'])
        for reason, label in [('inconsistent','rates vary'),('sources-changed','sessions changed'),
                              ('more-observations','30 min'),('counter-reset','counter restarted')]:
            record['accounts'][0]['reason'] = reason
            self.assertIn(label,self.consumer(record,provider,self.time)['text'])
        for bad in ['untrusted detail',{'value':'untrusted detail'},'__proto__','toString']:
            record['accounts'][0]['reason'] = bad
            text = self.consumer(record,provider,self.time)['text']
            self.assertNotIn('untrusted',text)
            self.assertNotIn('function',text)
            self.assertNotIn('≈',text)


if __name__ == '__main__':
    unittest.main()
