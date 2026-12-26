"""Frame observations must preserve document ancestry and ignore unrelated ads."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from services.webview_frames import merge_frames,NativeFrames
from services.site_browser import SiteBrowser, PageLoadError, BrowserRequired

ROOT='https://watch.example/episode/1'
OUTER='https://embed.example/wrapper'
PLAYER='https://player.example/embed/123'
STREAM='https://cdn.example/master.m3u8'


class FrameMergeTests(unittest.TestCase):
    def test_network_error_at_deadline_is_not_a_play_prompt(self):
        for document,error in [('chrome-error://chromewebdata/',PageLoadError),
                               ('edge-error://edgewebdata/',PageLoadError),(ROOT,BrowserRequired)]:
            browser=SiteBrowser()
            browser.enabled=True
            browser.session=dict(url=ROOT,target=ROOT,token='t',discovery=True,
                                 evaluation_result={'url':document,'interaction':True})
            with patch.dict(sys.modules,webview=Mock(windows=[object()])), \
                 patch('services.site_browser.time.monotonic',side_effect=[0,20]), \
                 patch.object(browser,'close') as close,patch('services.diagnostics.diagnostics.record'):
                with self.assertRaises(error):browser.discover(ROOT)
                if error is PageLoadError:close.assert_called_once_with('t')
                else:close.assert_not_called()

    def setUp(self):
        guard=patch('services.security_policy.require_public_link')
        guard.start();self.addCleanup(guard.stop)
    def root(self):return {'url':ROOT,'media':[],'embeds':[{'url':OUTER,'area':300000}],'drm':False,'interaction':False}
    def frames(self):
        return [{'key':1,'parent':None,'snapshot':{'url':OUTER,'media':[],'embeds':[{'url':PLAYER,'area':400000}]}},
                {'key':2,'parent':1,'snapshot':{'url':PLAYER,'media':[{'sources':[STREAM],'area':500000,'document':PLAYER}]}}]

    def test_moved_notice_needs_a_visible_large_embedded_frame(self):
        frames=self.frames()[:1]
        frames[0]['snapshot'].update(player_moved=True,embeds=[])
        self.assertTrue(merge_frames(self.root(),frames)['player_moved'])
        self.assertEqual(merge_frames(self.root(),frames)['moved_frames'],[OUTER])
        root=self.root()
        root['embeds'][0]['area']=12000
        self.assertFalse(merge_frames(root,frames).get('player_moved'))
        frames[0]['snapshot']['url']='https://other.example/'
        self.assertFalse(merge_frames(self.root(),frames).get('player_moved'))

    def test_broken_document_requires_visible_player_and_no_interaction(self):
        root=self.root()
        root['embeds'][0]['player_frame']=True
        frame={'key':1,'parent':None,'snapshot':{'url':OUTER},'status':404}
        for status in (404,410,500,502,503,504):
            result=merge_frames(root,[frame|{'status':status}])
            self.assertEqual(result['broken_frames'],[OUTER])
            self.assertEqual(result['broken_status'],{OUTER:status})
        for status in (200,401,403,429,None):
            self.assertFalse(merge_frames(root,[frame|{'status':status}]).get('broken_frames'))
        for key in ('verification','drm','ad_pending','media','players','embeds','interaction'):
            test=frame|{'snapshot':{'url':OUTER,key:[{}]}}
            self.assertFalse(merge_frames(root,[test]).get('broken_frames'),key)
        self.assertFalse(merge_frames(self.root(),[frame]).get('broken_frames'))
        root['embeds'][0]['area']=6001
        self.assertFalse(merge_frames(root,[frame]).get('broken_frames'))

    def test_automatic_switch_after_stable_failure_only(self):
        for transient in (False,True):
            browser=SiteBrowser()
            browser.enabled=True
            now=[0.0]
            switches=[]
            window=Mock()
            probe=Mock(failed_navigation=False)
            probe.network_candidates.return_value=[]
            probe.headers.return_value={}
            failed=self.root()
            failed['embeds'][0]['player_frame']=True
            good={'url':ROOT,'media':[{'sources':[STREAM],'area':300000,'document':ROOT}]}
            def evaluate(script):
                if 'button.kaynak-btn' in script:
                    switches.append(now[0])
                    return ['a','b']
                return good if switches or (transient and now[0]>=1) else failed
            window.evaluate_js.side_effect=evaluate
            probe.read.return_value=[{'key':1,'parent':None,'status':404,'snapshot':{'url':OUTER}}]
            browser.session=dict(url=ROOT,target=ROOT,token='t',discovery=True,window=window,
                                 closed=False,loaded=Mock(),requests={},candidates=[],frame_probe=probe)
            with patch.dict(sys.modules,webview=Mock(windows=[object()])), patch.object(browser,'finish_source'), \
                 patch('services.site_browser.time.monotonic',side_effect=lambda:now[0]), \
                 patch('services.site_browser.time.sleep',side_effect=lambda s:now.__setitem__(0,now[0]+s)), \
                 patch('services.diagnostics.diagnostics.record'):
                self.assertEqual(browser.discover(ROOT)['sources'],[STREAM])
            self.assertEqual(switches,[] if transient else [3.0])

    def test_document_failure_is_replaced_after_reload(self):
        probe=NativeFrames(None)
        for kind,status,expected in [('Document',404,404),('XHR',200,404),('Document',200,200)]:
            probe.observe_response({'type':kind,'response':{'url':OUTER,'status':status}})
            self.assertEqual(probe.document_status[OUTER],expected)
        probe.close()
        self.assertFalse(probe.document_status)

    def test_parent_chain_retained_and_player_area_bounded(self):
        result=merge_frames(self.root(),self.frames())
        self.assertEqual(result['media'][0]['sources'],[STREAM])
        self.assertEqual(result['media'][0]['document'],PLAYER)
        self.assertEqual(result['media'][0]['area'],300000)

    def test_failed_player_has_at_most_two_sibling_switches(self):
        window=Mock()
        window.evaluate_js.side_effect=[['1','2'],['2','3']]
        session={'window':window,'url':ROOT,'selected_signature':('old',)}
        result={'url':ROOT,'player_moved':True,'moved_frames':[OUTER]}
        self.assertTrue(SiteBrowser._try_alternative(session,result))
        self.assertNotIn('selected_signature',session)
        self.assertTrue(SiteBrowser._try_alternative(session,result))
        self.assertFalse(SiteBrowser._try_alternative(session,result))
        self.assertEqual(window.evaluate_js.call_count,2)

    def test_no_switch_after_user_takes_over_or_on_sensitive_frames(self):
        window=Mock()
        session={'window':window,'url':ROOT}
        result={'url':ROOT,'player_moved':True,'moved_frames':[OUTER]}
        for patch_data in ({'verification':True},{'drm':True},{'ad_pending':True},{'players':[{}]},
                           {'url':PLAYER},{'moved_frames':[OUTER,PLAYER]},{'player_moved':False}):
            self.assertFalse(SiteBrowser._try_alternative(session,result|patch_data))
        self.assertFalse(SiteBrowser._try_alternative(session|{'shown':True},result))
        window.evaluate_js.assert_not_called()

    def test_native_redirect_keeps_original_dom_frame_ancestry(self):
        frames=self.frames();final='https://final.example/player'
        frames[1]['navigation_urls']=[PLAYER,final]
        frames[1]['snapshot']['url']=final
        self.assertEqual(len(merge_frames(self.root(),frames)['media']),1)

    def test_stale_redirect_chain_cannot_attach_unrelated_document(self):
        frames=self.frames();frames[1]['navigation_urls']=[PLAYER,'https://old.example/player']
        frames[1]['snapshot']['url']='https://unrelated.example/ad'
        self.assertEqual(merge_frames(self.root(),frames)['media'],[])

    def test_out_of_order_native_events_supported(self):
        self.assertEqual(len(merge_frames(self.root(),list(reversed(self.frames())))['media']),1)

    def test_unrelated_frame_and_pixel_frame_not_promoted(self):
        unrelated={'key':3,'parent':None,'snapshot':{'url':'https://ads.example/ad','media':[{'sources':['https://ads.example/ad.mp4'],'area':999999}]}}
        root=self.root();root['embeds'].append({'url':'https://ads.example/ad','area':1})
        self.assertEqual(len(merge_frames(root,self.frames()+[unrelated])['media']),1)

    def test_frame_without_dom_ancestry_not_accepted(self):
        frames=self.frames();frames[1]['parent']=None
        self.assertEqual(merge_frames(self.root(),frames)['media'],[])

    def test_drm_and_interaction_propagated(self):
        frames=self.frames();frames[1]['snapshot'].update(drm=True,interaction=True)
        result=merge_frames(self.root(),frames)
        self.assertTrue(result['drm']);self.assertTrue(result['interaction'])

    def test_private_child_not_accepted(self):
        frames=self.frames();frames[1]['snapshot']['url']='http://127.0.0.1/secrets'
        self.assertEqual(merge_frames(self.root(),frames)['media'],[])

    def test_unsupported_backend_has_clean_fallback(self):
        frames=NativeFrames(object())
        self.assertFalse(frames.attach());self.assertEqual(frames.read('1'),[])
        frames.close();self.assertFalse(frames.active)

    def test_late_failure_does_not_cancel_new_navigation(self):
        frames=NativeFrames(object())
        old=Mock(NavigationId=1,Uri=ROOT,IsSuccess=False,WebErrorStatus='ConnectionReset')
        current=Mock(NavigationId=2,Uri=ROOT,IsSuccess=False,WebErrorStatus='Timeout')
        frames._navigation_started(None,old)
        frames._navigation_started(None,current)
        frames._navigation_finished(None,old)
        self.assertFalse(frames.failed_navigation)
        frames._navigation_finished(None,current)
        old.IsSuccess=True
        frames._navigation_finished(None,old)
        self.assertTrue(frames.failed_navigation)

    def test_retry_clears_failure_before_async_navigation_start(self):
        frames=NativeFrames(object())
        old=Mock(NavigationId=1,Uri=ROOT,IsSuccess=False,WebErrorStatus='ConnectionReset')
        frames._navigation_started(None,old)
        frames._navigation_finished(None,old)
        frames.control=Mock()
        frames.control.Invoke.side_effect=lambda callback:callback()
        system=Mock()
        system.Func={system.Object:lambda callback:callback}
        with patch.dict(sys.modules,{'System':system}):
            self.assertTrue(frames.retry_reset(ROOT))
            frames._navigation_finished(None,old)
            self.assertFalse(frames.failed_navigation)
            self.assertFalse(frames.retry_reset(ROOT))
        frames.control.CoreWebView2.Navigate.assert_called_once_with(ROOT)

    def test_only_initial_connection_reset_qualifies_for_reload(self):
        frames=NativeFrames(object())
        event=Mock(NavigationId=1,Uri=ROOT,IsSuccess=False,WebErrorStatus='ConnectionReset')
        frames._navigation_started(None,event)
        frames._navigation_finished(None,event)
        self.assertEqual(frames.reset_page,ROOT)
        frames._navigation_started(None,event)
        frames._navigation_finished(None,event)
        self.assertIsNone(frames.reset_page)
        aborted=NativeFrames(object())
        event.WebErrorStatus='ConnectionAborted'
        aborted._navigation_started(None,event)
        aborted._navigation_finished(None,event)
        self.assertEqual(aborted.reset_page,ROOT)
        for status in ('CertificateIsInvalid','OperationCanceled','Timeout'):
            probe=NativeFrames(object())
            event.WebErrorStatus=status
            probe._navigation_started(None,event)
            probe._navigation_finished(None,event)
            self.assertIsNone(probe.reset_page)

    def test_headers_belong_to_exact_source_and_exclude_unknown_credentials(self):
        frames=NativeFrames(object())
        frames.requests[STREAM]={'origin':'https://player.example','referer':PLAYER,'user-agent':'Browser-UA','cookie':'session=private','Authorization':'never-copy','X-Secret':'never-copy'}
        contexts=frames.headers([STREAM,'https://other.example/master.m3u8'])
        self.assertEqual(contexts[STREAM],{'Origin':'https://player.example','Referer':PLAYER,'User-Agent':'Browser-UA','Cookie':'session=private'})
        self.assertEqual(contexts['https://other.example/master.m3u8'],{})
        frames.close();self.assertEqual(frames.requests,{})

    def test_visible_preroll_keeps_same_parent_session_for_continue(self):
        import threading
        from services.site_browser import BrowserRequired
        browser=SiteBrowser();browser.enabled=True
        browser.session={'url':ROOT,'target':ROOT,'discovery':True,'closed':False,'token':'a'*32,
            'window':Mock(),'frame_probe':Mock(),'evaluation_result':{'url':ROOT,'media':[],
            'embeds':[{'url':PLAYER,'area':300000}],'interaction':True,'ad_pending':True}}
        with patch('webview.windows',[Mock()]),patch('services.source_operation.current_operation',return_value=None),patch('services.source_operation.report_stage'),patch('services.site_browser.time.monotonic',side_effect=[0,20]),patch.object(browser,'close') as close:
            with self.assertRaises(BrowserRequired):browser.inspect(ROOT,discovery=True)
            close.assert_not_called()
        self.assertEqual(browser.session['token'],'a'*32)

    def test_visible_player_initialization_gap_preserves_parent(self):
        from services.site_browser import BrowserRequired
        browser=SiteBrowser();browser.enabled=True
        browser.session={'url':ROOT,'target':ROOT,'discovery':True,'closed':False,'token':'a'*32,
            'shown':True,'player_seen':True,'window':Mock(),'frame_probe':Mock(),
            'evaluation_result':{'url':ROOT,'media':[],'players':[],'embeds':[],'interaction':False}}
        with patch('webview.windows',[Mock()]),patch('services.source_operation.current_operation',return_value=None),patch('services.source_operation.report_stage'),patch('services.site_browser.time.monotonic',side_effect=[0,20]),patch.object(browser,'close') as close:
            with self.assertRaises(BrowserRequired):browser.inspect(ROOT,discovery=True)
            close.assert_not_called()

    def test_continue_recreates_visible_control_once_and_keeps_token(self):
        browser=SiteBrowser();window=Mock();replacement=Mock()
        browser.session={'token':'a'*32,'closed':False,'window':window,'loaded':Mock(),'target':ROOT,'discovery':True}
        session=browser.session
        def create_visible(session,visible=False):session['window']=replacement
        with patch.object(browser,'_create_window',side_effect=create_visible) as create:
            browser.show('a'*32);browser.show('a'*32)
        create.assert_called_once_with(session,visible=True)
        window.destroy.assert_called_once();replacement.show.assert_called_once()
        self.assertEqual(session['token'],'a'*32);self.assertFalse(session['closed'])

    def test_first_show_preserves_pending_verification(self):
        browser=SiteBrowser();window=Mock()
        browser.session={'token':'a'*32,'closed':False,'window':window,'discovery':True,
                         'evaluation_result':{'verification':True}}
        browser.show('a'*32)
        window.destroy.assert_not_called()
        window.show.assert_called_once()

    def test_continue_does_not_reload_verification_session(self):
        browser=SiteBrowser();window=Mock()
        browser.session={'token':'a'*32,'closed':False,'window':window,'loaded':Mock(),'target':ROOT,'discovery':True,'shown':True}
        browser.show('a'*32)
        window.show.assert_called_once();window.load_url.assert_not_called()
