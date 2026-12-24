"""Bundle tracked application source and the staged Windows x64 runtime."""
from pathlib import Path
import subprocess
import sys
import zipfile

src = Path(__file__).resolve().parents[1]
core = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
if sys.version_info[:2] != (3, 12) or Path(sys.executable).resolve().parent != core/'runtime':
    raise SystemExit('Use staged Python 3.12')
if not (src / '.git').exists():
    raise SystemExit('Build from a Git checkout to package only tracked source files.')
tracked = subprocess.check_output(['git','ls-files','-z','--','app'],cwd=src).decode('utf8').split('\0')
seen=set()
def add(file, name):
    name = Path(name).as_posix()
    if name.casefold() in seen or file.is_symlink() or file.is_junction() or len(name)>125:
        raise ValueError(name)
    if set(Path(name.casefold()).parts)&{'.git','..','.env'} or file.suffix.lower() in {'.dpapi','.key','.sqlite','.sqlite3','.db','.mp4','.mp3','.wav','.mov','.env','.pfx','.log','.pem'}:
        raise ValueError(name)
    seen.add(name.casefold())
    package.write(file,name)

with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED,compresslevel=4) as package:
    add(core/'Launcher.exe','Launcher.exe')
    for name in ('run.py','LICENSE','README.md','requirements.txt'):
        add(src/name, name)
    for name in tracked:
        if not name: continue
        f=src/name
        if f.parent == src/'app' and f.suffix == '.py':
            add(f,name)
        elif name.startswith('app/static/') and f.suffix in {'.css','.html','.js','.json','.svg'}:
            add(f,name)
        else:
            raise ValueError(name)
    for path in ('runtime','vendor'):
        for f in sorted((core/path).rglob('*')):
            if not f.is_file(): continue
            sub=f.relative_to(core/path)
            if set(sub.parts)&{'__pycache__','tests','test'} or f.suffix.lower() in {'.pyc','.pdb','.h','.hpp','.lib','.onnx'}: continue
            if f.name in ('direct_url.json','RECORD') or f.name.startswith('opencv_videoio_ffmpeg'): continue
            if path=='vendor':
                if sub.parts[0].startswith(('pillow_heif','_pillow_heif','libde265-','libgcc_s_','libheif-','libstdc++-','libwinpthread-','libx265-','bin')): continue
                if len(sub.parts)>1 and sub.parts[0]=='onnxruntime' and sub.parts[1] in ('tools','datasets','backend','quantization','transformers'): continue
            add(f,f.relative_to(core))
    for name in ('app/open_runtime.py','app/server.py','app/static/creator.html','runtime/pythonw.exe','runtime/LICENSE.txt'):
        if name.casefold() not in seen: raise ValueError(name)
print(len(seen),'files',out.stat().st_size,'bytes')
