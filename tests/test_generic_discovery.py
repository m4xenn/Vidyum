"""Offline tests for provider-independent discovery and credential scoping."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch
from http.cookiejar import CookieJar
from urllib.request import Request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from yt_dlp.utils import DownloadError
from services.media_discovery import public_url, choose_media
from services.generic_resolver import GenericResolver, apply_source_context, can_discover_after, generic_resolver, announced_episode
from services.site_resolver import extract_media_info, site_resolver
from services.site_browser import BrowserRequired, PageLoadError

PAGE='https://cinema.example/watch/something'
FRAME='https://player.example/e/123'
STREAM='https://cdn.example/media/master.m3u8'
EPISODE='https://www.hdfilmizle.to/dizi/synthetic-episode/sezon-1/bolum-1/'
NEW_EPISODE=EPISODE.replace('.to/','.vip/')


def observation(sources=None,**extra):
    return dict(title='Example film',url=PAGE,thumbnail='https://cinema.example/poster.jpg',
                sources=sources or [],embeds=[],**extra)


class DiscoveryPolicyTests(unittest.TestCase):
    def test_episode_notice_requires_exact_host_path_and_scheme(self):
        self.assertEqual(announced_episode(EPISODE,NEW_EPISODE),NEW_EPISODE)
        for target in (NEW_EPISODE+'?secret=1',NEW_EPISODE+'#fragment',NEW_EPISODE.replace('https:','http:'),
                       NEW_EPISODE.replace('.vip/','.vip.other.example/'),NEW_EPISODE.replace('bolum-1','bolum-2'),
                       'https://127.0.0.1/',None):
            self.assertIsNone(announced_episode(EPISODE,target))
        self.assertIsNone(announced_episode(EPISODE+'?session=x',NEW_EPISODE))
        self.assertIsNone(announced_episode(NEW_EPISODE,EPISODE))
    def test_public_addresses_only(self):
        for url in ['https://cdn.example/master','http://player.example/video','https://8.8.8.8/a']:
            self.assertTrue(public_url(url))
        for url in [None,{},'file:///secret','https://localhost/a','http://127.0.0.1/a','https://10.0.0.1/a','https://[::1]/a','https://cdn.local/a','https://u:p@cdn.example/a','https://cdn.example:5056/a','https://cdn.example/has space']:
            self.assertFalse(public_url(url))

    def test_dns_private_or_mixed_resolution_rejected(self):
        for addresses in [[(2,1,6,'',('127.0.0.1',443))],[(2,1,6,'',('93.184.216.34',443)),(2,1,6,'',('192.168.1.1',443))]]:
            with patch('services.media_discovery.socket.getaddrinfo',return_value=addresses):
                self.assertFalse(public_url(PAGE,resolve=True))

    def test_fallback_only_for_extraction_failures(self):
        self.assertTrue(can_discover_after(PAGE,DownloadError('Unsupported URL: '+PAGE)))
        for message in ['DRM protected: no video formats','Login required','Network timeout','Private video','Sign in','copyright unsupported URL']:
            self.assertFalse(can_discover_after(PAGE,DownloadError(message)))

    def test_interactive_verification_only_for_pages_with_a_browser(self):
        error=DownloadError('HTTP Error 503: Cloudflare challenge')
        with patch('services.extension_bridge.extension_bridge.available',return_value=False),patch('services.site_browser.site_browser.enabled',False):
            self.assertFalse(can_discover_after(PAGE,error))
            with patch('services.site_browser.site_browser.enabled',True):
                self.assertTrue(can_discover_after(PAGE,DownloadError('[generic] Got HTTP Error 403 caused by Cloudflare anti-bot challenge')))
                self.assertFalse(can_discover_after(STREAM,error))
        with patch('services.extension_bridge.extension_bridge.available',return_value=True):
            self.assertTrue(can_discover_after(PAGE,error))
            self.assertFalse(can_discover_after(STREAM,error))
            self.assertFalse(can_discover_after(PAGE,DownloadError('Login required: complete the CAPTCHA')))
            self.assertFalse(can_discover_after(PAGE,DownloadError('HTTP Error 503: Service unavailable')))

    def test_generic_page_reset_uses_available_browser_once(self):
        reset=DownloadError("ERROR: [generic] bolum-1: Unable to download webpage: ConnectionResetError(10054, 'reset')")
        with patch('services.extension_bridge.extension_bridge.available',return_value=False) as connected, \
                patch('services.site_browser.site_browser.enabled',False), \
                patch.object(generic_resolver,'pending',return_value=False), \
                patch.object(generic_resolver,'extract',return_value={'id':'episode'}) as browser:
            ydl=Mock()
            ydl.extract_info.side_effect=reset
            with self.assertRaises(DownloadError):extract_media_info(ydl,PAGE)
            browser.assert_not_called()
            connected.return_value=True
            self.assertEqual(extract_media_info(ydl,PAGE,True)['id'],'episode')
            browser.assert_called_once_with(ydl,PAGE,fresh=True)
            for url in (STREAM+'?token=123',PAGE+'.mp4',PAGE+'.m4s','http://127.0.0.1/watch'):
                self.assertFalse(can_discover_after(url,reset))
            for text in ('[youtube] Unable to download webpage: ConnectionResetError',
                         '[generic] Unable to download fragment: ConnectionResetError',
                         'DRM '+str(reset),'Login required '+str(reset)):
                self.assertFalse(can_discover_after(PAGE,DownloadError(text)))
            connected.return_value=False
            with patch('services.site_browser.site_browser.enabled',True):
                self.assertTrue(can_discover_after(PAGE,reset))

    def test_html5_templates_do_not_mask_real_player(self):
        ydl=Mock()
        with patch.object(generic_resolver,'pending',return_value=False),patch.object(generic_resolver,'extract',return_value={'id':'real'}) as fallback:
            for template in ('${adData.video}','%24%7BadData.video%7D'):
                info={'extractor':'html5','formats':[{'url':PAGE+'/'+template}]}
                ydl.extract_info.return_value=info
                self.assertEqual(extract_media_info(ydl,PAGE),{'id':'real'})
                info['formats'].append({'url':STREAM})
                self.assertEqual(extract_media_info(ydl,PAGE),info)
            self.assertEqual(fallback.call_count,2)

    def test_native_success_never_opens_browser(self):
        ydl=Mock();ydl.extract_info.return_value={'id':'native'}
        with patch.object(generic_resolver,'pending',return_value=False),patch.object(generic_resolver,'extract') as fallback:
            self.assertEqual(extract_media_info(ydl,PAGE),{'id':'native'})
        fallback.assert_not_called()
    def test_public_page_403_uses_browser_but_not_private_or_direct_media(self):
        self.assertTrue(can_discover_after(PAGE,DownloadError('HTTP Error 403: Forbidden')))
        self.assertFalse(can_discover_after(STREAM,DownloadError('HTTP Error 403: Forbidden')))
        self.assertFalse(can_discover_after(PAGE,DownloadError('Login required HTTP Error 403')))
        ydl=Mock();ydl.extract_info.side_effect=DownloadError('HTTP Error 403: Forbidden')
        with patch.object(generic_resolver,'pending',return_value=False),patch.object(generic_resolver,'extract',return_value={'id':'browser'}) as fallback:
            self.assertEqual(extract_media_info(ydl,PAGE)['id'],'browser');fallback.assert_called_once()

    def test_unsupported_native_uses_discovery(self):
        ydl=Mock();ydl.extract_info.side_effect=DownloadError('Unsupported URL: '+PAGE)
        with patch.object(generic_resolver,'pending',return_value=False),patch.object(generic_resolver,'extract',return_value={'id':'generic'}) as fallback:
            self.assertEqual(extract_media_info(ydl,PAGE,True),{'id':'generic'})
        fallback.assert_called_once_with(ydl,PAGE,fresh=True)

    def test_drm_native_error_is_preserved(self):
        ydl=Mock();ydl.extract_info.side_effect=DownloadError('DRM: no video formats')
        with patch.object(generic_resolver,'pending',return_value=False),patch.object(generic_resolver,'extract') as fallback:
            with self.assertRaises(DownloadError):extract_media_info(ydl,PAGE)
        fallback.assert_not_called()

    def test_existing_site_with_other_provider_can_fallback(self):
        ydl=Mock()
        with patch.object(site_resolver,'extract',side_effect=ValueError('Unknown provider')),patch.object(generic_resolver,'extract',return_value={'id':'new-provider'}) as fallback:
            self.assertEqual(extract_media_info(ydl,'https://www.fullhdfilmizlesene.now/film/other/')['id'],'new-provider')
        fallback.assert_called_once()

    def test_main_video_wins_over_small_ad(self):
        data={'url':PAGE,'media':[{'sources':['https://ads.example/ad.mp4'],'area':10000}, {'sources':[STREAM],'area':300000,'document':FRAME}]}
        selected=choose_media(data)
        self.assertEqual(selected['sources'],[STREAM])
        self.assertEqual(selected['source_headers'][STREAM]['Referer'],FRAME)

    def test_explicit_preview_scope_survives_dom_and_network_selection(self):
        data={'url':PAGE,'media':[{'sources':[STREAM],'area':300000,'document':FRAME,'preview':True}]}
        self.assertEqual(choose_media(data)['content_scope'],'preview')
        network=[{'url':STREAM,'document':FRAME,'mime':'application/vnd.apple.mpegurl','status':200}]
        self.assertEqual(choose_media(data,network)['content_scope'],'preview')
        data['media'][0]['preview']=False
        self.assertEqual(choose_media(data,network)['content_scope'],'unknown')

    def test_equal_unrelated_videos_are_not_merged(self):
        data={'media':[{'sources':[STREAM],'area':10000},{'sources':['https://ads.example/ad.mp4'],'area':10000}]}
        self.assertIsNone(choose_media(data))

    def test_small_parent_ad_does_not_hide_larger_embedded_player(self):
        data={'media':[{'sources':['https://ads.example/ad.mp4'],'area':10000,'document':PAGE}],
              'embeds':[{'url':FRAME,'area':300000}]}
        self.assertIsNone(choose_media(data))

    def test_same_player_variants_survive(self):
        second=STREAM.replace('master','other-quality')
        data={'media':[{'sources':[STREAM,second],'area':10000},{'sources':[STREAM],'area':10000}]}
        self.assertEqual(choose_media(data)['sources'],[STREAM,second])

    def test_blob_requires_matching_document_and_unique_network_source(self):
        data={'media':[{'sources':[],'blob':True,'document':FRAME,'area':1000}]}
        network=[{'url':STREAM,'headers':{'Referer':FRAME}}]
        self.assertEqual(choose_media(data,network)['sources'],[STREAM])
        self.assertIsNone(choose_media(data,[{'url':STREAM,'headers':{'Referer':PAGE}}]))
        self.assertIsNone(choose_media(data,network+[{'url':STREAM+'?ad=1','headers':{'Referer':FRAME}}]))

    def test_drm_and_private_media_rejected(self):
        with self.assertRaisesRegex(ValueError,'DRM'):choose_media({'drm':True})
        self.assertIsNone(choose_media({'media':[{'sources':['http://127.0.0.1/a']}]}))

    def test_cookie_scoped_to_media_host_and_not_global_header(self):
        ydl=Mock();ydl.params={'http_headers':{'Cookie':'old=secret','Referer':'old','Accept':'*/*'}};ydl.cookiejar=CookieJar()
        apply_source_context(ydl,STREAM,{'Cookie':'session=secret','Referer':FRAME,'User-Agent':'Browser-UA','Authorization':'do-not-copy'})
        self.assertNotIn('Cookie',ydl.params['http_headers']);self.assertNotIn('Authorization',ydl.params['http_headers'])
        same=Request('https://cdn.example/media/segment.ts');ydl.cookiejar.add_cookie_header(same)
        other=Request('https://other.example/media/segment.ts');ydl.cookiejar.add_cookie_header(other)
        outside=Request('https://cdn.example/account');ydl.cookiejar.add_cookie_header(outside)
        subdomain=Request('https://other.cdn.example/media/segment.ts');ydl.cookiejar.add_cookie_header(subdomain)
        self.assertEqual(same.get_header('Cookie'),'session=secret')
        self.assertIsNone(other.get_header('Cookie'));self.assertIsNone(outside.get_header('Cookie'))
        self.assertIsNone(subdomain.get_header('Cookie'))
    def test_existing_http_transport_does_not_keep_pre_browser_headers(self):
        ydl=Mock();ydl.params={'http_headers':{'User-Agent':'Old-UA'}};ydl.cookiejar=CookieJar()
        director=Mock();ydl.__dict__['_request_director']=director
        apply_source_context(ydl,STREAM,{'Referer':FRAME,'User-Agent':'Browser-UA'})
        director.close.assert_called_once();self.assertNotIn('_request_director',vars(ydl))
        self.assertEqual(ydl.params['http_headers']['User-Agent'],'Browser-UA')


class GenericTraversalTests(unittest.TestCase):
    def setUp(self):
        self.browser=Mock();self.resolver=GenericResolver(browser=self.browser)
        self.guard=patch('services.generic_resolver.public_url',side_effect=lambda value,resolve=False:public_url(value))
        self.guard.start();self.addCleanup(self.guard.stop)

    def test_history_identity_includes_site_and_meaningful_query(self):
        identity=self.resolver.media_identity
        self.assertNotEqual(identity('https://first.example/watch/123'),identity('https://second.example/watch/123'))
        self.assertNotEqual(identity('https://first.example/watch?id=1'),identity('https://first.example/watch?id=2'))
        self.assertEqual(identity(PAGE),identity(PAGE+'?utm_source=share'))

    def test_redirect_requires_host_change_and_no_result(self):
        from services.site_browser import changed_page_host
        from services.diagnostics import NavigationIssue
        from services.extension_bridge import CompanionTimeout
        self.assertFalse(changed_page_host('https://www.example.com/test','https://example.com/new'))
        self.assertFalse(changed_page_host('https://www.hdfilmcehennemi.nl/test','https://www.hdfilmcehennemi.is/test'))
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.return_value={'url':'https://another.example/landing'}
        for connected in (False,True):
            with patch('services.extension_bridge.extension_bridge.available',return_value=connected),patch('services.extension_bridge.extension_bridge.resolve',side_effect=CompanionTimeout()):
                with self.assertRaises(NavigationIssue) as caught:self.resolver.details(PAGE)
                self.assertEqual(caught.exception.code,'page_redirect')
        self.browser.discover.return_value={'url':'https://another.example/landing','sources':[STREAM]}
        self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)

    def test_missing_player_uses_typed_fallback(self):
        from services.site_browser import NoPlayerFound
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=NoPlayerFound('no player')
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve',return_value={'stream':STREAM}) as resolve:
            self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
            resolve.assert_called_once_with(PAGE,automatic=True)

    def test_foreign_browser_session_never_opens_extension(self):
        self.browser.enabled=True
        self.browser.session={'url':'https://other.example/','target':PAGE,'token':'other'}
        self.browser.discover.side_effect=ValueError('busy')
        with patch('services.extension_bridge.extension_bridge.resolve') as resolve:
            with self.assertRaises(ValueError):self.resolver.details(PAGE)
            resolve.assert_not_called()
            self.browser.close.assert_not_called()

    def test_active_adapter_window_is_not_replaced(self):
        self.browser.enabled=True
        for extra in ({'shown':True},{'evaluation_result':{'verification':True}}):
            self.browser.session={'url':PAGE,'token':'open','discovery':False,**extra}
            with patch('services.extension_bridge.extension_bridge.resolve') as resolve:
                with self.assertRaises(BrowserRequired) as caught:self.resolver.details(PAGE)
                self.assertEqual(caught.exception.verification,'evaluation_result' in extra)
                resolve.assert_not_called()
                self.browser.close.assert_not_called()
                self.browser.discover.assert_not_called()

    def test_supported_adapter_preserves_prompt_on_timeout(self):
        self.browser.enabled=True
        self.browser.session={'url':PAGE,'token':'open','discovery':False}
        with patch('services.extension_bridge.extension_bridge.resolve',side_effect=ValueError('timeout')) as resolve:
            with self.assertRaises(BrowserRequired) as caught:self.resolver.details(PAGE)
            self.assertEqual(caught.exception.token,'open')
            resolve.assert_called_once_with(PAGE,automatic=True)
            self.browser.close.assert_not_called()

    def test_no_browser_prompt_for_dead_player(self):
        from services.site_browser import PlayerUnavailable
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=PlayerUnavailable()
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve') as resolve:
            with self.assertRaises(PlayerUnavailable):self.resolver.details(PAGE)
            resolve.assert_not_called()
        self.assertFalse(self.resolver.pending(PAGE))

    def test_automatic_player_precedes_connected_companion(self):
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.return_value=observation([STREAM])
        with patch('services.extension_bridge.extension_bridge.resolve') as resolve:
            self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
            resolve.assert_not_called()

    def test_setup_can_outlast_first_discovery_budget(self):
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=BrowserRequired('token')
        with patch('services.extension_bridge.extension_bridge.available',return_value=False):
            with self.assertRaises(BrowserRequired):self.resolver.details(PAGE)
        self.resolver.jobs[PAGE]['started']-=90
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve',return_value={'stream':STREAM}) as resolve:
            self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
            resolve.assert_called_once_with(PAGE,automatic=True)
            self.assertNotIn(PAGE,self.resolver.jobs)

    def test_connected_companion_resolves_ambiguous_player_once(self):
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=BrowserRequired('token')
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve',return_value={'stream':STREAM}) as resolve:
            self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
            self.assertEqual(self.resolver.details(PAGE,fresh=True)['stream'],STREAM)
            resolve.assert_called_once_with(PAGE,automatic=True)
            self.browser.close.assert_called_once_with('token')

    def test_verification_keeps_original_window_and_does_not_launch_extension(self):
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=[BrowserRequired('token',verification=True),observation([STREAM])]
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve') as resolve:
            with self.assertRaises(BrowserRequired):self.resolver.details(PAGE)
            self.browser.session={'token':'token'}
            self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
            resolve.assert_not_called()
            self.browser.close.assert_not_called()

    def test_moved_source_does_not_launch_another_copy(self):
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=BrowserRequired('token',player_moved=True)
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve') as resolve:
            with self.assertRaises(BrowserRequired):self.resolver.details(PAGE)
            resolve.assert_not_called()

    def test_network_failure_offers_only_original_page_to_companion(self):
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=PageLoadError('Network error')
        with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve',return_value={'stream':STREAM}) as resolve:
            self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
            resolve.assert_called_once_with(PAGE,automatic=True)

    def test_migrated_episode_retries_with_verified_identity(self):
        self.browser.enabled=True
        self.browser.session=None
        for failure in (BrowserRequired('current'), PageLoadError('Network error')):
            resolver=GenericResolver(browser=self.browser)
            prompt=BrowserRequired('old',player_moved=True)
            prompt.notice=NEW_EPISODE
            prompt.page_title='Example film'
            reset=isinstance(failure,PageLoadError)
            self.browser.discover.side_effect=[prompt,failure]+([PageLoadError('Network error')] if reset else [])
            with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve',return_value={'stream':STREAM}) as resolve:
                self.assertEqual(resolver.details(EPISODE)['stream'],STREAM)
                self.assertEqual(resolver.details(EPISODE,fresh=True)['stream'],STREAM)
                resolve.assert_called_once_with(NEW_EPISODE.replace('.vip/','.live/') if reset else NEW_EPISODE,expected_title='Example film',original_url=EPISODE,automatic=True)
                self.assertNotIn(EPISODE,resolver.jobs)
                self.assertIn(EPISODE,resolver.cache)

    def test_migrated_episode_never_retries_challenge_or_mismatch(self):
        self.browser.enabled=True
        self.browser.session=None
        for failure in (BrowserRequired('new',verification=True),ValueError('DRM'),ValueError('wrong episode')):
            prompt=BrowserRequired('old',player_moved=True)
            prompt.notice=NEW_EPISODE
            prompt.page_title='Example film'
            self.browser.discover.side_effect=[prompt,failure]
            with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve') as resolve:
                with self.assertRaises(ValueError):GenericResolver(browser=self.browser).details(EPISODE)
                resolve.assert_not_called()

    def test_announced_episode_network_failure_without_extension(self):
        from services.site_browser import EpisodeConnectionError
        prompt=BrowserRequired('old',player_moved=True)
        prompt.notice=NEW_EPISODE
        prompt.page_title='Example film'
        self.browser.enabled=True
        self.browser.session=None
        self.browser.discover.side_effect=[prompt,PageLoadError('Network error'),PageLoadError('Network error')]
        with patch('services.extension_bridge.extension_bridge.available',return_value=False):
            with self.assertRaises(EpisodeConnectionError):
                self.resolver.details(EPISODE)
        self.assertNotIn(EPISODE,self.resolver.jobs)
        self.assertNotIn(EPISODE,self.resolver.cache)

    def test_dead_migrated_player_only_tries_bound_episode(self):
        from services.site_browser import PlayerUnavailable
        prompt=BrowserRequired('old',player_moved=True)
        prompt.notice=NEW_EPISODE
        prompt.page_title='Example film'
        self.browser.enabled=True
        self.browser.session=None
        live=NEW_EPISODE.replace('.vip/','.live/')
        for outcome in ({'stream':STREAM},ValueError('timeout'),ValueError('DOWNLOAD_PAUSED')):
            resolver=GenericResolver(browser=self.browser)
            self.browser.discover.side_effect=[prompt,PageLoadError('reset'),PlayerUnavailable()]
            with patch('services.extension_bridge.extension_bridge.available',return_value=True),patch('services.extension_bridge.extension_bridge.resolve',side_effect=[outcome]) as resolve:
                if isinstance(outcome,dict):
                    self.assertEqual(resolver.details(EPISODE)['stream'],STREAM)
                elif str(outcome)=='DOWNLOAD_PAUSED':
                    with self.assertRaisesRegex(ValueError,'DOWNLOAD_PAUSED'):resolver.details(EPISODE)
                else:
                    with self.assertRaises(PlayerUnavailable):resolver.details(EPISODE)
                resolve.assert_called_once_with(live,expected_title='Example film',original_url=EPISODE,automatic=True)
                self.assertNotIn(EPISODE,resolver.jobs)

    def test_announced_host_reset_recovers_permanent_destination_once(self):
        prompt=BrowserRequired('old',player_moved=True)
        prompt.notice=NEW_EPISODE
        prompt.page_title='Example film'
        self.browser.enabled=True
        self.browser.session=None
        live=NEW_EPISODE.replace('.vip/','.live/')
        self.browser.discover.side_effect=[prompt,PageLoadError('reset'),observation([STREAM])|{'url':live}]
        with patch('services.extension_bridge.extension_bridge.resolve') as resolve:
            self.assertEqual(self.resolver.details(EPISODE)['stream'],STREAM)
            resolve.assert_not_called()
        self.browser.discover.assert_called_with(live,parent_url=None)
        self.assertEqual(self.browser.discover.call_count,3)

    def test_announced_episode_preserves_original_job_and_cache(self):
        prompt=BrowserRequired('old',player_moved=True)
        prompt.notice=NEW_EPISODE
        prompt.page_title='Example film'
        self.browser.discover.side_effect=[prompt,observation([STREAM])|{'url':NEW_EPISODE}]
        result=self.resolver.details(EPISODE)
        self.assertEqual(result['stream'],STREAM)
        self.browser.discover.assert_called_with(NEW_EPISODE,parent_url=None)
        self.browser.close.assert_called_once_with('old')
        self.assertEqual(self.resolver.details(EPISODE,fresh=True),result)
        self.assertEqual(self.browser.discover.call_count,2)

    def test_announced_episode_follows_exact_live_document(self):
        prompt=BrowserRequired('old',player_moved=True)
        prompt.notice=NEW_EPISODE
        prompt.page_title='Example film'
        live=NEW_EPISODE.replace('.vip/','.live/')
        self.browser.discover.side_effect=[prompt,observation([STREAM])|{'url':live}]
        self.assertEqual(self.resolver.details(EPISODE)['stream'],STREAM)
        self.browser.discover.assert_called_with(NEW_EPISODE,parent_url=None)
        self.assertIsNone(announced_episode(EPISODE,live))

    def test_announced_episode_rejects_other_title_redirect_preview_or_second_move(self):
        prompt=BrowserRequired('old',player_moved=True)
        prompt.notice=NEW_EPISODE
        prompt.page_title='Example film'
        for override in ({'title':'Other episode'},{'url':PAGE},{'content_scope':'preview'},{'sources':[]}):
            self.browser.discover.side_effect=[prompt,observation([STREAM])|{'url':NEW_EPISODE,'_handoff_token':'test'}|override]
            with self.assertRaisesRegex(ValueError,'aynı video'):
                self.resolver.details(EPISODE)
            self.browser.release_handoff.assert_called_with('test')
            self.assertFalse(self.resolver.pending(EPISODE))
        self.browser.discover.side_effect=[prompt,prompt]
        with self.assertRaises(BrowserRequired):self.resolver.details(EPISODE)

    def test_nested_frames_keep_top_page_identity(self):
        nested='https://another-player.example/watch/xyz'
        self.browser.discover.side_effect=[observation(embeds_unused=True)|{'embeds':[{'url':FRAME,'area':1000}]},
            {'url':FRAME,'embeds':[{'url':nested,'area':1000}]}, {'url':nested,'sources':[STREAM]}]
        data=self.resolver.details(PAGE)
        self.assertEqual(data['title'],'Example film');self.assertEqual(data['stream'],STREAM)
        self.assertEqual(self.browser.discover.call_args.kwargs['parent_url'],FRAME)

    def test_same_page_watch_cover_preserves_parent_and_title(self):
        watch=PAGE+'?vod=hd'
        self.browser.discover.side_effect=[observation(watch_pages=[watch]),{'url':watch,'sources':[STREAM]}]
        data=self.resolver.details(PAGE)
        self.assertEqual(data['stream'],STREAM);self.assertEqual(data['title'],'Example film')
        self.assertEqual(self.browser.discover.call_args.kwargs['parent_url'],PAGE)

    def test_watch_cover_cannot_change_origin_path_or_be_ambiguous(self):
        for links in [['https://ad.example/watch?vod=hd'],[PAGE+'/other?vod=hd'],[PAGE+'?a=1',PAGE+'?a=2'],[PAGE]]:
            browser=Mock();browser.discover.return_value=observation(watch_pages=links)
            resolver=GenericResolver(browser=browser)
            with self.assertRaises(ValueError):resolver.details(PAGE)
            self.assertEqual(browser.discover.call_count,1)

    def test_cycles_and_frame_count_bounded(self):
        self.browser.discover.side_effect=lambda url,parent_url=None:{'url':url,'embeds':[{'url':PAGE,'area':1000},{'url':url+'/next','area':1000}]}
        with self.assertRaisesRegex(ValueError,'bulunamadı'):self.resolver.details(PAGE)
        self.assertLessEqual(self.browser.discover.call_count,6)

    def test_handoff_resumes_exact_frame(self):
        self.browser.discover.side_effect=[observation()|{'embeds':[{'url':FRAME,'area':1000}]},BrowserRequired('a'*32),{'url':FRAME,'sources':[STREAM]}]
        with self.assertRaises(BrowserRequired):self.resolver.details(PAGE)
        self.assertTrue(self.resolver.pending(PAGE))
        self.assertEqual(self.resolver.details(PAGE)['stream'],STREAM)
        self.assertEqual([call.args[0] for call in self.browser.discover.call_args_list],[PAGE,FRAME,FRAME])

    def test_closed_hls_preview_requires_new_player(self):
        self.browser.discover.return_value=observation([STREAM],_handoff_token='token',source_types={STREAM:'hls'})
        self.resolver.details(PAGE)
        self.browser.adopt_handoff.return_value=True
        self.resolver.details(PAGE,fresh=True)
        self.assertEqual(self.browser.discover.call_count,1)
        self.browser.adopt_handoff.return_value=None
        self.resolver.details(PAGE,fresh=True)
        self.assertEqual(self.browser.discover.call_count,2)

    def test_cache_and_fresh_resolution(self):
        now=[0];self.resolver.clock=lambda:now[0]
        self.browser.discover.return_value=observation([STREAM])
        self.resolver.details(PAGE);self.resolver.details(PAGE)
        self.assertEqual(self.browser.discover.call_count,1)
        self.resolver.details(PAGE,fresh=True)
        self.assertEqual(self.browser.discover.call_count,1)
        now[0]=61
        self.resolver.details(PAGE,fresh=True)
        self.assertEqual(self.browser.discover.call_count,2)

    def test_native_lookup_does_not_wait_for_browser_work(self):
        started=threading.Event();release=threading.Event()
        def inspect(*args,**kwargs):
            started.set();release.wait(3)
            return observation([STREAM])
        self.browser.discover.side_effect=inspect
        worker=threading.Thread(target=lambda:self.resolver.details(PAGE))
        worker.start()
        try:
            self.assertTrue(started.wait(1))
            done=threading.Event()
            check=threading.Thread(target=lambda:(self.resolver.pending('https://youtube.com/watch?v=other'),done.set()))
            check.start()
            self.assertTrue(done.wait(.5),'Native extraction lookup blocked by hidden browser')
            check.join(1)
        finally:
            release.set();worker.join(3)

    def test_private_redirect_and_frame_never_accepted(self):
        self.browser.discover.return_value={'url':'http://127.0.0.1/private','sources':[STREAM]}
        with self.assertRaises(ValueError):self.resolver.details(PAGE)
        self.assertFalse(self.resolver.pending(PAGE))

    def test_expired_handoff_does_not_skip_native_forever(self):
        now=[0];resolver=GenericResolver(browser=self.browser,clock=lambda:now[0])
        self.browser.discover.side_effect=BrowserRequired('a'*32)
        with self.assertRaises(BrowserRequired):resolver.details(PAGE)
        now[0]=181
        self.assertFalse(resolver.pending(PAGE))

    def test_drm_does_not_try_another_player(self):
        self.browser.discover.side_effect=ValueError('DRM korumalı')
        with self.assertRaisesRegex(ValueError,'DRM'):self.resolver.details(PAGE)
        self.assertEqual(self.browser.discover.call_count,1)


if __name__=='__main__':unittest.main()
