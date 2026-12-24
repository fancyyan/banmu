"""Offline fixtures. Film names and IMDb-shaped identifiers are synthetic."""
from pathlib import Path
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import asyncio
import catalog, finder, download
from engine import Sample
from finder import Film,Query,LookupFailure,query

TEST_MOVIE=Path('Test Film (2031) [tt9000000001].zh-CN.srt')

def sample(**updates):
    args={'app':'com.wbd.stream','title':'Test Film','position':900,'state':'Playing','duration':6000}
    return Sample(**(args|updates))

class Sources(TestCase):
    def test_queries(self):
        self.assertEqual(query("Test Film: Part Two (2032)"),Query('Test Film: Part Two',2032))
        self.assertEqual(query("示例电影2 2032"),Query('示例电影2',2032))
        self.assertEqual(query("Test Series S01E02"),Query('Test Series',None,1,2))
        self.assertEqual(query("2097"),Query("2097"))
        self.assertRaises(LookupFailure,query,"https://not-a-title")
    def test_catalog_names(self):
        f=Film('示例电影：第二部',2032,'tt9000000002')
        self.assertNotIn('/',Film('../../a/b',2007,'tt1234567').filename)
        files=[Path(f.filename),TEST_MOVIE]
        self.assertEqual(download.cached(query('示例电影 第二部 2032'),files),files[0])
        self.assertEqual(download.cached(query('tt9000000001'),files),TEST_MOVIE)
        self.assertIsNone(download.cached(query('Test Film 2032'),files))
        self.assertIsNone(download.cached(query('Test Film 2'),files))
        remake=Path(Film('Test Film',2037,'tt9000000003').filename)
        self.assertIsNone(download.cached(query('Test Film'),files+[remake]))
        self.assertEqual(download.cached(query('Test Film 2037'),files+[remake]),remake)
        episode=Path(Film('My Series',2031,'tt9000000004',1,2).filename)
        self.assertEqual(download.cached(query('My Series S01E02'),[episode]),episode)
        self.assertIsNone(download.cached(query('My Series S01E03'),[episode]))
        self.assertIsNone(download.cached(query('My Series'),[episode]))
        joined=Path(Film('A & B',2031,'tt9000000005').filename)
        self.assertEqual(download.cached(query('A and B 2031'),[joined]),joined)
        self.assertIsNone(download.cached(query('AB 2031'),[joined]))
        misleading=Path(Film('tt9000000001',2031,'tt9000000006').filename)
        self.assertIsNone(download.cached(query('tt9000000001'),[misleading]))
    def test_no_ambiguous_title(self):
        def meta(year,ident):return dict(name='Test Film',id=ident,releaseInfo=str(year),type='movie')
        with patch.object(finder,'get',return_value={'metas':[meta(2031,'tt9000000001'),meta(2037,'tt9000000003')]}):
            self.assertIsNone(finder.lookup(Query("Test Film"))[0])
            self.assertEqual(finder.lookup(Query("Test Film",2031))[0].imdb,'tt9000000001')
            self.assertIsNone(finder.lookup(Query("Duplicate"))[0])
    def test_distinguish_search_alias_from_full_title(self):
        film=dict(name="One and Two",id="tt1234567",year=2004,type="movie")
        other=dict(film,id="tt2234567",year=2008)
        entries=dict(metas=[film,other])
        actual=dict(meta=dict(film,runtime="141 min"))
        alternate=dict(meta=dict(other,name="Commentary: One & Two"))
        with patch.object(finder,'get',side_effect=[entries,actual,alternate]):
            result,items=finder.lookup(Query("One & Two"),8501)
            self.assertEqual(result.imdb,film["id"])
            self.assertEqual(items[-1].name,"Commentary: One & Two")
        for detail in [dict(meta=other),dict(meta=dict(other,runtime="140 min")),LookupFailure("missing")]:
            with patch.object(finder,'get',side_effect=[entries,actual,detail]):
                self.assertIsNone(finder.lookup(Query("One and Two"),8501)[0])
    def test_only_follow_cinemeta_same_record(self):
        from unittest.mock import MagicMock
        path="/meta/movie/tt1234567.json"
        url="https://"+finder.CM+path
        origin="https://"+finder.CM_LIVE
        def fake(code,target=None):
            reply=MagicMock()
            reply.__enter__.return_value=reply
            reply.status_code=code
            reply.is_redirect=code==307
            reply.headers={"location":target} if target else {}
            reply.iter_content.return_value=[b'{"meta":{}}']
            return reply
        with patch("requests.Session.get",side_effect=[fake(307,origin+path),fake(200)]) as req:
            self.assertEqual(finder.get(url),{"meta":{}})
            self.assertEqual(req.call_count,2)
        for bad in [origin+path+"?q=test",origin+"/meta/movie/tt7654321.json","https://test.invalid"+path]:
            with patch("requests.Session.get",return_value=fake(307,bad)) as req:
                self.assertRaises(LookupFailure,finder.get,url)
                self.assertEqual(req.call_count,1)
    def test_max_episode_title_index_and_cache(self):
        import apple
        from types import SimpleNamespace
        finder.episode_index.cache_clear()
        self.addCleanup(finder.episode_index.cache_clear)
        show=dict(name='My Series',id='tt9876543',type='series',year=2022)
        episodes=[dict(id=f"tt9876543:2:{i}",season=2,episode=i,name=name)
                  for i,name in [(4,'First & Last'),(5,'After'),(6,'Repeat'),(7,'Repeat')]]
        with patch('finder.get',side_effect=[{'metas':[show]},{'meta':dict(show,videos=episodes)}]) as api:
            for title,number in [('First and Last',4),('After',5)]:
                p=SimpleNamespace(title=title,artist='My Series',series_name=None)
                s=sample(title=apple.movie_title(p),series=apple.series_label(p))
                q=download.automatic(s)
                self.assertIsNone(download.cached(q,[TEST_MOVIE]))
                picked,_=finder.lookup(q)
                self.assertEqual((picked.season,picked.episode),(2,number))
            duplicate=download.automatic(sample(title="Repeat",series="My Series"))
            picked,choices=finder.lookup(duplicate)
            self.assertIsNone(picked)
            self.assertEqual([c.episode for c in choices],[6,7])
            self.assertRaises(LookupFailure,finder.lookup,Query('My Series',episode_title='Missing'))
            self.assertEqual(api.call_count,2)
            self.assertNotIn('Last',str(api.call_args_list))
        self.assertEqual(apple.series_label(SimpleNamespace(title="",artist="Movie")),"")
        self.assertEqual(apple.series_label(SimpleNamespace(title="Movie",artist="HBO Max")),"")
        self.assertEqual(apple.series_label(SimpleNamespace(title="Movie",artist="https://invalid.example")),"")
        self.assertNotEqual(apple.asset_key(dict(app="Max",duration=3600,series="My Series",title="First"),"asset"),
                            apple.asset_key(dict(app="Max",duration=3600,series="My Series",title="After"),"asset"))
    def test_no_remote_url_injection(self):
        with patch('requests.Session.get') as web:
            for url in ['file:///tmp/x','http://api.thesubtitledb.org/get/5','https://api.thesubtitledb.org.evil.com/get/5',
                        'https://user@127.0.0.1','https://subs5.strem.io@localhost/','https://files.thesubtitledb.org/test']:
                self.assertRaises(LookupFailure,finder.get,url,file=True)
            web.assert_not_called()
    def test_no_replace(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'user.srt'
            path.write_text('private')
            with self.assertRaises(LookupFailure):finder.save_new(path,b'new')
            self.assertEqual(path.read_text(),'private')
    def test_source_fallback_and_cached(self):
        filedata=''.join(f'{i+1}\n00:00:{5*i:02},000 --> 00:00:{5*i+3:02},000\n字幕测试\n\n' for i in range(10)).encode()
        with patch("os_provider.get_key", return_value=""), TemporaryDirectory() as folder,patch('finder.tsdb',side_effect=LookupFailure()),patch('finder.opensubs',return_value=[
                dict(subtitleFileName='SampleMovie.srt',lang='zho',source='fallback',url='https://subs5.strem.io/test')
            ]) as fake,patch('finder.get',return_value=filedata):
            f=Film('My Movie',2012,'tt1234567')
            result=finder.fetch(f,folder=Path(folder))
            self.assertEqual(result.provider,'fallback')
            self.assertTrue(catalog.subtitle(result.path))
            self.assertEqual(finder.fetch(f,folder=Path(folder)).provider,'本地字幕库')
            fake.assert_called_once()
    def test_apple_metadata(self):
        self.assertIsNone(download.automatic(sample(title='')))
        self.assertIsNone(download.automatic(sample(title='https://example.test/a')))
        self.assertIsNone(download.automatic(sample(title='Test',episode=1)))
        self.assertIsNone(download.automatic(sample(duration=20)))
        self.assertEqual(download.automatic(sample(title=''),'tt1234567'),Query('tt1234567'))
        self.assertEqual(download.automatic(sample(series='剧名',season=1,episode=2)),Query('剧名',None,1,2))

class OnAir(IsolatedAsyncioTestCase):
    async def test_load_and_cancel(self):
        s=sample()
        ident=catalog.identity(s,'t')
        d=download.Downloads()
        d.transition(ident)
        d.since-=4
        with patch('download.perform',return_value=download.Outcome(finder.Result(TEST_MOVIE,'mock',25))) as fake,patch('catalog.subtitle',return_value=True):
            d.auto(s,"",TEST_MOVIE,'t',{})
            d.auto(s,"",None,'t',{'t':'already'})
            self.assertIsNone(d.task)
            d.auto(s,"",None,'t',{})
            await d.task
            self.assertEqual(d.ready(s,ident),TEST_MOVIE)
            d.auto(s,"",None,'t',{})
            fake.assert_called_once()
            d.command('d Test Film 2031',s)
            await d.task
            d.transition(('another',))
            self.assertIsNone(d.ready(s,ident))
    async def test_offline_and_user_choice(self):
        d=download.Downloads()
        s=sample()
        d.transition(('film',))
        d.command("offline",s)
        d.since-=4
        d.auto(s,"",None,'t',{})
        self.assertIsNone(d.task)
        d.command('online',s)
        with patch("download.perform",return_value=download.Outcome(choices=[Film('A',2020,'tt1234567')])):
            d.auto(s,"",None,'t',{})
            await d.task
            self.assertIsNone(d.ready(s,('film',)))
            self.assertEqual(len(d.choices),1)
            d.command("x 1",s)
            await d.task
            self.assertTrue(d.manual)
