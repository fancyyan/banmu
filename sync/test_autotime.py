"""Synthetic clocks and intro markers, independent of the compatibility table."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import autotime as a
import settings
from engine import Sample, Engine
from test_engine import TV

class Checks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ref=a.Alignment(105,5,5,100,.8)
        self.profile=a.Profile(pre_roll=10,to_theme=3,through_intro=82)
        self.path=Path('Sample Series (2030) S01E01 [tt9000000004].zh-CN.srt')
        for mock in [patch("autotime.save_points"),patch("autotime.resume_points",return_value=[]),
                     patch.object(a,"PROFILES",{("tt9000000004",1):self.profile})]:
            mock.start()
            self.addCleanup(mock.stop)
        self.clock=Engine(TV())
        self.timing=a.AutoTiming()
    def observe(self,*positions):
        for pos in positions:
            self.timing.observe(Sample("Max","Episode","Playing",pos,3600,1,1,"Sample Series"))
    async def load(self):
        with patch('autotime.inspect_track',return_value=self.ref):
            self.timing.update(self.path,False,self.clock)
            await self.timing.task
            self.timing.update(self.path,False,self.clock)
    async def test_recap_then_titles(self):
        self.observe(0,20,112,113,114,197,198)
        await self.load()
        self.assertEqual(self.clock.delay_ms,110000)
        self.assertEqual(self.timing.evidence,(112,197))
        self.clock.adjust(1000)
        self.timing.update(self.path,False,self.clock)
        self.assertEqual(self.clock.offset_ms,1000)
    async def test_requires_two_agreeing_destinations(self):
        self.ref=a.Alignment(85.25,5.25,5.25,100,.8)
        self.observe(0,12,72,73,80)
        await self.load()
        self.assertEqual(self.clock.delay_ms,0)
        self.observe(157,158)
        self.timing.update(self.path,False,self.clock)
        self.assertEqual(self.clock.delay_ms,69750)
        self.assertEqual(self.timing.phase,"paired")
        self.assertIsNone(a.paired_delay(self.ref,self.profile,[(12,72),(80,180)]))
    async def test_no_skip_no_change(self):
        self.observe(500,502,520,900)
        await self.load()
        self.assertEqual(self.clock.delay_ms,0)
    async def test_ordinary_skip_and_reverse(self):
        self.observe(0,10,20,50,80,110,112,113,4,5,190,191)
        await self.load()
        self.assertEqual(self.clock.delay_ms,0)
    async def test_manual_wins(self):
        self.observe(15,112,113)
        await self.load()
        self.assertEqual(self.clock.delay_ms,110000)
        self.timing.update(self.path,True,self.clock)
        self.assertEqual(self.clock.delay_ms,0)
    async def test_intro_only(self):
        await self.load()
        self.observe(120,197,198)
        self.timing.update(self.path,False,self.clock)
        self.assertEqual(self.clock.delay_ms,110000)
    async def test_missing_reference(self):
        self.ref=None
        self.observe(20,112,113)
        await self.load()
        self.assertEqual(self.clock.delay_ms,0)
    async def test_outlier_jump(self):
        self.observe(20,112,270,271)
        await self.load()
        self.assertEqual(self.clock.delay_ms,0)
    async def test_estimate_differs_per_episode(self):
        different=a.Alignment(85,5,5,100,.8)
        self.assertEqual(a.landing_delay(different,self.profile,20,92),90)
        self.assertIsNone(a.landing_delay(different,self.profile,20,112))
    def test_generic_requires_real_intro_ends_and_both_skips(self):
        ref=a.Alignment(82,2,2,100,.8,80)
        observed=[(10,92),(100,176)]
        self.assertEqual(a.generic_delay(ref,observed),(92,92,176))
        self.assertIsNone(a.generic_delay(ref,observed[:1]))
        self.assertIsNone(a.generic_delay(self.ref,observed))
        self.assertIsNone(a.generic_delay(ref,[(10,92),(100,200)]))
        self.assertIsNone(a.generic_delay(ref,[(10,50),(60,134)]))
        self.assertEqual(a.theme_duration([(82,'(theme concludes)')],2),80)
        self.assertIsNone(a.theme_duration([(82,'(music plays)')],2))
    def test_cross_match_and_wrong_track(self):
        short=[(6,'(theme playing)')]+[(140+11.5*i,'artificial phrase '+str(i)) for i in range(105)]
        long=[(at+100,line) for at,line in short]
        self.assertIsNone(a.measure([(at+3,'x') for at,_ in short],short,long))
        self.assertIsNone(a.measure(short,short,[(at,'unrelated') for at,_ in long]))
        self.assertEqual(a.measure(short,short,long).track_intro,6)
        self.assertEqual(a.measure(long,short,long).track_intro,106)


class Checkpoint(unittest.TestCase):
    def test_private_state_and_recovery(self):
        with TemporaryDirectory() as folder:
            state=Path(folder)/'state'
            path=Path(folder)/'Synthetic.srt'
            path.touch()
            with patch.object(settings,'STATE',state):
                points=[(10,92),(100,176)]
                a.save_points(path,3600,points)
                checkpoint=state/'.agent-jumps'
                self.assertEqual(checkpoint.stat().st_mode & 0o777,0o600)
                self.assertNotIn(path.name,checkpoint.read_text())
                self.assertEqual(a.resume_points(path,3600),points)
                self.assertEqual(a.resume_points(path,7200),[])
                with patch('autotime.time.time',return_value=checkpoint.stat().st_mtime+601):
                    self.assertEqual(a.resume_points(path,3600),[])
