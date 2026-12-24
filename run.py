"""Start a standalone, loopback-only instance of Chaoming Video Open."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
import urllib.request
import webbrowser


def available(base):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with client.open(base+'/api/health',timeout=1.5) as r:
            if r.url != base+'/api/health' or json.loads(r.read(2048)).get('edition') != 'chaoming-video-open':
                raise RuntimeError("端口已被其他程序使用。")
            return True
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',nargs='?',choices=('open','admin','start'),default='open')
    parser.add_argument('--port',type=int,default=8836)
    args=parser.parse_args()
    if not 1024 <= args.port <= 65535 or args.port in (8814,8834,8835):
        parser.error('请选择独立的开源版端口。')
    root=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'ChaomingAI'/'VideoOpen'/'data'
    os.environ['MERCHANT_APP_DATA']=str(root)
    os.environ['VOICE_EXPORT_DIR']=str(root/'exports')
    os.environ['MERCHANT_CUSTOMER_MUSIC_DIR']=str(root/'uploads'/'operator-music')
    os.environ['PORT']=str(args.port)
    folder=root/'tools'/'9.1'
    if all((folder/name).is_file() for name in ('ffmpeg.exe','ffprobe.exe')):
        os.environ['PATH']=str(folder)+os.pathsep+os.environ.get('PATH','')
    sys.path.insert(0,str(Path(__file__).resolve().parent/'app'))
    import server
    base=f'http://127.0.0.1:{args.port}'
    def show():
        for _ in range(80):
            if available(base):
                break
            time.sleep(.15)
        else:
            raise RuntimeError('无法连接开源版。')
        target=base+'/'
        if args.action=='admin':
            import customers
            target=base+'/customers#ticket='+customers.store_for(server).issue_admin_ticket()
        if not webbrowser.open(target,new=2):
            raise RuntimeError('请检查默认浏览器。')
    if args.action!='start':
        if available(base):
            return show()
        threading.Thread(target=show,daemon=True).start()
    server.main()


if __name__ == '__main__':
    main()
