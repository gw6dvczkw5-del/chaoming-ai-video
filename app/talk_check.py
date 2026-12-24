"""Non-destructive, sampled screening. Never use a score to reject or re-bill a take."""
from collections import deque
import subprocess
import tempfile
from pathlib import Path


def review(srv, path, text, meta, *, mode='standard'):
    if mode not in ('standard', 'detailed'):
        raise ValueError('请选择标准抽查或细查。')
    import cv2
    import numpy as np
    from photo_caption_check import _scan, _words
    density = 2 if mode == 'detailed' else 1
    fps, w = 5 * density, 480
    duration = meta['duration']
    if not 0 < duration <= 181 or not meta['display_width']:
        raise ValueError('请使用 3 分钟以内的口播原片。')
    h = max(2,round(w*meta['display_height']/meta['display_width']/2)*2)
    if h > 1420:
        raise ValueError('原片比例异常，暂时无法抽查。')
    cmd=[srv.FFMPEG,'-v','error','-nostdin','-protocol_whitelist','file,pipe','-i',str(path)]
    def run(args):
        return subprocess.run(cmd+args,check=True,timeout=90,capture_output=True,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
    sound=None
    if meta.get('has_audio'):
        audio = np.frombuffer(run(['-vn','-ac','1','-ar','8000','-f','s16le','-']),np.int16)
        size=8000//fps
        if len(audio)>=size:
            sound=np.sqrt(np.mean(audio[:len(audio)//size*size].reshape(-1,size).astype(float)**2,axis=1))
    model=Path(__file__).with_name('models')/'talk-yunet.onnx'
    detector=cv2.FaceDetectorYN.create('onnx',np.frombuffer(model.read_bytes(),np.uint8),
                                      np.empty(0,np.uint8),(w,h),.63,.3,30)
    # Compare over the same 200 ms even when looking at the in-between frames.
    previous, positions, mouths = (deque(maxlen=density) for _ in range(3))
    ocr_stride = max(5, round(duration*fps/(18*density)))
    face_flags,teeth,jumps,mismatch=[],[],[],[]
    hits=lost=quiet=0
    with tempfile.TemporaryDirectory(prefix='talk-check-') as tmp:
        # Pipe frames individually to keep memory bounded even with portrait 2K originals.
        frames=[]
        process=subprocess.Popen(cmd+['-vf',f'fps={fps},scale={w}:{h}','-an','-threads','1',
            '-pix_fmt','bgr24','-f','rawvideo','-'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            i=0
            while i<=181*fps:
                buf=process.stdout.read(w*h*3)
                if len(buf)!=w*h*3:break
                image=np.frombuffer(buf,np.uint8).reshape(h,w,3)
                small=cv2.cvtColor(cv2.resize(image,(96,72)),cv2.COLOR_BGR2GRAY)
                at=i/fps
                cut=any(cv2.absdiff(prev,small).mean()>36 for prev in previous)
                if cut:
                    jumps.append(at)
                    mouths.clear()
                    positions.clear()
                    previous.clear()
                previous.append(small)
                if i%ocr_stride==0 and text:
                    file=Path(tmp)/f'{i:05}.jpg'
                    file.write_bytes(cv2.imencode('.jpg',image)[1].tobytes())
                    frames.append(file)
                detected=detector.detect(image)[1]
                boxes=[] if detected is None else [r for r in detected if min(r[2],r[3])>38]
                if len(boxes):
                    hits+=1
                    box=max(boxes,key=lambda q:q[2]*q[3])
                    x,y,a,b=[int(t) for t in box[:4]]
                    if any(max(abs(x-px),abs(y-py),abs(a-pa))>pa*.35 for px,py,pa in positions):
                        face_flags.append(at)
                    if min(x,y,w-x-a,h-y-b)<4:face_flags.append(at)
                    positions.append((x,y,a))
                    cx,cy=int((box[10]+box[12])/2),int((box[11]+box[13])/2)
                    dx,dy=int(.21*a),int(.11*b)
                    crop=image[max(0,cy-dy):min(h,cy+dy),max(0,cx-dx):min(w,cx+dx)]
                    if not crop.size:
                        face_flags.append(at)
                        i+=1
                        continue
                    roi=cv2.resize(crop,(50,24))
                    light=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
                    white=np.mean((light[:,:,1]<67)&(light[:,:,2]>162))
                    teeth.append((at,float(white)))
                    current=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
                    if mouths and sound is not None and i<len(sound) and sound[i]>max(220,np.percentile(sound,40)) and all(cv2.absdiff(mouth,current).mean()<5 for mouth in mouths):
                        quiet+=1
                        if quiet==3*density:mismatch.append(max(0,at-.6))
                    else:quiet=0
                    mouths.append(current)
                    lost=0
                else:
                    lost+=1
                    if lost==fps:face_flags.append(max(0,at-(fps-1)/fps))
                    mouths.clear()
                    positions.clear()
                    quiet=0
                i+=1
            if process.wait(timeout=12) or not i:raise ValueError('无法解码原片，请检查文件。')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
        ocr='unchecked'
        if frames:
            try:ocr=_scan(frames,_words(text))
            except Exception:pass
    bright=[at for n,(at,v) in enumerate(teeth) if any(abs(v-v2)>.22 for _,v2 in teeth[max(0,n-density):n])]
    visibility=hits/max(i,1)>.35
    def item(label,flags,why,normal,uncertain=''):
        result={'name':label,'state':'review' if flags else 'limited' if uncertain else 'normal',
                'note':why if flags else uncertain or normal,'times':[]}
        for stamp in flags:
            if not result['times'] or stamp-result['times'][-1]>=1:
                result['times'].append(round(stamp,2))
                if len(result['times'])==5:break
        return result
    face_note='' if visibility else '正脸可用帧不足，请回看原片。'
    audio_note=('缺少可用声音。' if sound is None or np.max(sound)<150 else face_note)
    result={'seconds':round(duration,2),'sampled':i,'checks':[
        item('人物构图',face_flags,'人脸位置、大小变化或检测中断，请核对变形与出框。','未发现明显跳位。',face_note),
        item('牙齿外观',bright,'嘴部亮区变化明显，请核对牙齿和光线。','未发现显著亮区突变。',face_note or ('牙齿可见度不足。' if not any(v>.04 for _,v in teeth) else '')),
        item('声音与口型', mismatch,'有声时嘴部变化较小，请核对。','未发现长时间有声不动。',audio_note),
        item('原片字幕',[0] if ocr=='detected' else [],'画面疑似含台词字幕，请检查全片。','抽样未发现重复台词字幕。','未能核对画面文字。' if ocr=='unchecked' else ''),
        item('镜头衔接',jumps,'检测到画面突变，可能是正常换镜。','抽样中未见强烈跳切。')
    ]}
    if mode == 'detailed':
        result.update(mode=mode, sampling_fps=fps)
    return result
