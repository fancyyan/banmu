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
        def response(url):
            if '/catalog/' in url:return entries
            if film['id'] in url:return actual
            if isinstance(alternate,LookupFailure):raise alternate
            return alternate
        with patch.object(finder,'get',side_effect=response):
            result,items=finder.lookup(Query("One & Two"),8501)
            self.assertEqual(result.imdb,film["id"])
            self.assertEqual(items[-1].name,"Commentary: One & Two")
        for alternate in [dict(meta=other),dict(meta=dict(other,runtime="140 min")),LookupFailure("missing"),
                          dict(meta=dict(other,name=['invalid'])),dict(meta=dict(other,name='!!!')),
                          dict(meta=dict(other,imdb_id=film["id"],runtime='90 min')),
                          dict(meta=dict(other,year=2021,runtime='90 min'))]:
            with patch.object(finder,'get',side_effect=response):
                self.assertIsNone(finder.lookup(Query("One and Two"),8501)[0])

    def test_namesakes_large_catalog_and_release_year(self):
        entries=[dict(id=f'tt{9100000+i}',name='Test Film',type='movie',year=1980+i)
                 for i in range(12)]
        records={r['id']:dict(r,runtime='107 min') for r in entries}
        records[entries[1]['id']]['year']+=1
        records[entries[2]['id']]['name']='Another Film'
        winner=entries[10]['id']
        records[winner]['runtime']='131 min'
        def response(url):
            if '/catalog/' in url:return dict(metas=entries)
            record=records[Path(url).stem]
            if record is None:raise LookupFailure('timeout')
            return dict(meta=record)
        with patch.object(finder,'get',side_effect=response), patch('catalog.local_files',return_value=[]), \
             patch('download.fetch') as fetch:
            request=download.automatic(sample(duration=7914))
            download.perform(request,7914)
            fetch.assert_called_once_with(Film('Test Film',1990,winner,runtime=7860),7914)
            fetch.reset_mock()
            # A similarly timed edition near the end of the catalog blocks
            # the winner. Both viable editions must fit on the phone.
            last=entries[-1]['id']
            for value in [dict(entries[-1],runtime='132 min'),dict(entries[-1]),None]:
                records[last]=value
                outcome=download.perform(request,7914)
                self.assertEqual([c.imdb for c in outcome.choices[:2]],[winner,last])
                fetch.assert_not_called()
            self.assertIsNone(finder.lookup(request)[0])
            selected,_=finder.lookup(Query('Test Film',1981),6420)
            self.assertEqual((selected.year,selected.runtime),(1981,6420))

    def test_missing_details_are_never_tie_breakers(self):
        films=[Film('Demo',2000+i,f'tt{9200000+i}',runtime=5400) for i in range(6)]
        with patch.object(finder,'detail',side_effect=lambda f,verify:f), \
             patch.object(finder.time,'monotonic',side_effect=[0,1,20,20,20,20,20]):
            result,choices=finder.match_movies(films,5400)
            self.assertIsNone(result)
            self.assertEqual(len(choices),6)
            self.assertEqual(sum(c.runtime is None for c in choices),5)

    def test_namesake_beyond_first_fifty_prevents_false_match(self):
        entries=[dict(id=f'tt{9300000+i}',name='Test Film',year=1960+i) for i in range(51)]
        details={r['id']:dict(r,runtime='90 min') for r in entries}
        for r in [entries[0],entries[-1]]:
            details[r['id']]['runtime']='131 min'
        def response(url):
            if '/catalog/' in url:return dict(metas=entries)
            return dict(meta=details[Path(url).stem])
        with patch.object(finder,'get',side_effect=response):
            result,choices=finder.lookup(Query('Test Film'),7914)
            self.assertIsNone(result)
            self.assertEqual([f.year for f in choices[:2]],[1960,2010])
            details[entries[0]['id']]['runtime']='95 min'
            self.assertEqual(finder.lookup(Query('Test Film'),7914)[0].year,2010)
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
