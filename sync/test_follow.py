"""Tests with an isolated subtitle library and synthetic timelines."""
from unittest import TestCase
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import tempfile
from engine import Engine,Sample
from test_engine import TV
from catalog import resolve,subtitle,identity
import apple
import catalog
import settings

def sample(**kw):
    base=dict(app='com.wbd.stream',title='',state='Playing',position=10,duration=240)
    return Sample(**(base|kw))
class Tests(TestCase):
    def test_blank_title_is_not_a_match(self):
        path=Path('Test Film.zh-CN.srt')
        self.assertIsNone(resolve(sample(),'', [path], {}))
        self.assertEqual(resolve(sample(),'id',[path],{'id':path.name}),path)
        self.assertIsNone(resolve(sample(),'different',[path],{'id':path.name}))
    def test_title_and_year(self):
        path=Path('Test Film (2031).zh-CN.srt')
        for title in ['Test Film 2031','Test Film (2031)','test film 2031']:
            self.assertEqual(resolve(sample(title=title),'',[path],{}),path)
        for title in ['Test Film','Test Film 2032','Test Film: Part Two 2031']:
            self.assertIsNone(resolve(sample(title=title),'',[path],{}))
    def test_only_configured_library_and_state(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state'
            lib=Path(d)/'lib'
            lib.mkdir()
            data='1\n00:00:01,000 --> 00:00:02,000\n测试\n'
            track=lib/'测试.srt'
            track.write_text(data,encoding='utf-8')
            (Path(d)/'outside.srt').write_text(data,encoding='utf-8')
            (lib/'.hidden.srt').write_text(data,encoding='utf-8')
            with patch.object(settings,'STATE',state),patch.object(catalog,'LIB',lib):
                self.assertEqual(catalog.local_files(),[track])
                self.assertEqual(catalog.load(),{})
                catalog.save({'asset':track.name})
                self.assertEqual(catalog.load(),{'asset':track.name})
                self.assertEqual((state/'associations.json').stat().st_mode & 0o777,0o600)
    def test_names(self):
        t=Path("My Film.zh-CN.srt")
        self.assertEqual(resolve(sample(title="My Film"),'', [t],{}),t)
        self.assertIsNone(resolve(sample(title="My Film"),'',[t,Path("MyFilm.chs.srt")],{}))
        self.assertIsNone(resolve(sample(title="My Film",season=1,episode=9),'',[t],{}))
        p=Path('剧名 S01E09.srt')
        self.assertEqual(resolve(sample(series="剧名",season=1,episode=9),'',[p],{}),p)
    def test_media_changed(self):
        self.assertNotEqual(identity(sample(),''),identity(sample(duration=239),''))
    def test_not_arbitrary_data(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'film.srt'
            p.write_text('not an srt')
            self.assertFalse(subtitle(p))
            p.write_text('1\n00:00:00,010 --> 00:00:01,000\nTest\n')
            self.assertTrue(subtitle(p))
            q=Path(d)/'copy.srt'
            q.symlink_to(p)
            self.assertFalse(subtitle(q))
    def test_max_artist_title(self):
        p=SimpleNamespace(title="",artist="Test Film: Part Two")
        self.assertEqual(apple.movie_title(p),"Test Film: Part Two")
        for a in ("HBO Max","unknown","user@example.org","https://test.invalid/movie","a"*36,"x\nitem","",None):
            self.assertEqual(apple.movie_title(SimpleNamespace(title=None,artist=a)),"")
        self.assertEqual(apple.movie_title(SimpleNamespace(title="Primary",artist="Other")),"Primary")
        self.assertEqual(apple.movie_title(SimpleNamespace(title="Max",artist="Alternate")),"Alternate")
    def test_equal_duration_and_reused_asset_different_episodes(self):
        import hashlib
        a=dict(app='Max',duration=1900)
        self.assertEqual(apple.asset_key(a,'demo'),hashlib.sha256(b"Max|demo|1900").hexdigest())
        first=dict(a,series='Test Series',season=1,episode=1)
        next_ep=dict(first,episode=2)
        other_season=dict(first,season=2)
        self.assertEqual(len({apple.asset_key(row,'demo') for row in (a,first,next_ep,other_season)}),4)
        self.assertEqual(apple.asset_key(first,'demo'),apple.asset_key(dict(first,series='TEST SERIES'),'demo'))
    def test_sources(self):
        self.assertTrue(apple.is_hbo(SimpleNamespace(identifier='com.wbd.stream',name='Max')))
        self.assertFalse(apple.is_hbo(SimpleNamespace(identifier='com.apple.tv',name='Apple TV')))
        self.assertFalse(apple.is_hbo(None))
        with self.assertRaises(settings.SetupError):settings.lan('192.0.2.1')  # TEST-NET-1
    def test_probe_sequence(self):
        class Sim(TV):
            def __call__(self,cmd):
                super().__call__(cmd)
                if isinstance(cmd,bytes):self.s['end']=220000
                return self.s.copy()
        tv=Sim()
        eng=Engine(tv)
        with patch.object(Path,'read_bytes',return_value=b'sample'):
            from io import BytesIO
            with patch.object(Path,'open',side_effect=lambda *_:BytesIO(b'sample')):
                for pos,state in [(10,'Playing'),(40,'Playing'),(41,'Paused'),(41,'Paused'),(39,'Playing'),(69,'Playing'),(59,'Playing')]:
                    eng.tick(sample(position=pos,state=state),Path('Test Film.srt'))
                    self.assertEqual(tv.s['playing'],state=='Playing')
                    self.assertEqual(tv.s['pos'],pos*1000)
                eng.tick(None,None)
                self.assertFalse(tv.s['playing'])
        self.assertEqual(tv.calls.count(b'sample'),1)
