"""Local smoke tests. No real projects, credentials, API requests or paid generation."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

ROOT = Path(__file__).resolve().parent


class LocalWorkbench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if 'server' in sys.modules:
            raise RuntimeError('Use a fresh Python process to isolate application data.')
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.data = data = Path(temp.name).resolve()
        os.environ.update(MERCHANT_APP_DATA=str(data), MERCHANT_CUSTOMER_MUSIC_DIR=str(data/'imports'),
                          VOICE_EXPORT_DIR=str(data/'exports'), ZHAOMING_CLOUD_DRIVER='disabled')
        sys.path.insert(0, str(ROOT / 'app'))
        import server, customers
        assert server.ROOT == data and server.CODE_ROOT == (ROOT/'app').resolve()
        cls.server = server
        cls.store = customers.store_for(server)
        cls.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.base = f'http://127.0.0.1:{cls.http.server_port}'
        cls.client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.http.server_close)
        cls.addClassCleanup(cls.http.shutdown)

    def get(self, path):
        with self.client.open(self.base+path, timeout=12) as r:
            return r.read().decode()

    def test_routes(self):
        self.assertEqual(json.loads(self.get('/api/health'))['edition'],'chaoming-video-open')
        for path in ['/', '/customer', '/customers', '/classic']:
            self.assertIn('<html', self.get(path).lower())
        self.assertIn('id="studioNavTools"', self.get('/'))
        self.assertEqual(json.loads(self.get('/api/open/media'))['state'], 'ready')
        self.assertEqual(json.loads(self.get('/api/music-presets'))['tracks'], [])
        with self.assertRaises(urllib.error.HTTPError) as blocked:
            self.get('/api/share/qr')
        self.assertEqual(blocked.exception.code, 410)

    def test_registration(self):
        from customer_store import Error
        phone = '139' + ''.join(secrets.choice('0123456789') for _ in range(8))
        password = secrets.token_urlsafe(24)
        with self.assertRaises(Error):
            self.store.register(phone)
        self.assertEqual(self.store.register(phone, password=password)['status'], 'pending')
        with self.store.connect() as db:
            owner = db.execute('SELECT id FROM accounts WHERE phone=?', (phone,)).fetchone()[0]
        self.store.review_account(owner, 'approve')
        with self.assertRaises(Error):
            self.store.login_phone(phone, password+'x')
        self.assertTrue(self.store.login_phone(phone, password))
        ticket = self.store.issue_admin_ticket()
        self.assertTrue(self.store.admin_login(ticket))
        with self.assertRaises(Error):
            self.store.admin_login(ticket)

    def test_recordings_empty(self):
        self.assertEqual(self.server.voice_index_read(), [])

    def test_service_disabled(self):
        caps = json.loads(self.get('/api/h3/capabilities'))
        self.assertFalse(caps['configured'])
        self.assertFalse(self.server.external_allowed('/customers'))
        self.assertFalse(self.server.external_allowed('/api/creator/options'))
        self.assertEqual(self.server.find_task({'data':{'task_id':'demo1234'}}),'demo1234')

    def test_title_layout(self):
        import promo_director_finish
        banner = promo_director_finish._banner('门店日常','欢迎到店')
        self.assertEqual(banner.size,(1080,560))

    def test_multipart(self):
        raw = (b'--abc\r\nContent-Disposition: form-data; name="title"\r\n\r\nhello\r\n'
               b'--abc\r\nContent-Disposition: form-data; name="photo"; filename="sample.png"\r\n\r\n'
               b'\x00\x01\x02\r\n--abc--\r\n')
        fields, files = self.server.parse_multipart(raw, b'abc')
        self.assertEqual(fields['title'],'hello')
        self.assertEqual(files['photo'][:2],('sample.png',b'\x00\x01\x02'))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Install FFmpeg for render checks')
    def test_offline_video(self):
        import promo
        job = self.data / 'smoke'
        job.mkdir()
        clips = []
        for color in ['red','blue']:
            path = job/(color+'.mp4')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',f'color={color}:s=160x96:r=30:d=3',
                            '-an','-c:v','libx264',str(path)], check=True, timeout=30)
            clips.append(path)
        cuts = [dict(source_start=0, duration=2, caption='A', transition='cut'),
                dict(source_start=.25, duration=2, caption='B', transition='dissolve')]
        output = promo.compose(job, 'footage', None, clips, cuts, None, None, 0, '', '',
                               'source', 0, {}, 'ffmpeg','ffprobe')
        self.assertAlmostEqual(self.server.media_duration(output),4,delta=.09)
        self.assertTrue((job/'captions.srt').stat().st_size > 0)


if __name__ == '__main__':
    unittest.main()
