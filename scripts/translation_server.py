"""Run pinned official llama.cpp / Tencent Hy-MT2 assets on a GitHub Ubuntu runner."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import tarfile
import tempfile
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


SERVER_BUILD = 'b11669'
SERVER_NAME = f'llama-{SERVER_BUILD}-bin-ubuntu-x64.tar.gz'
SERVER_URL = f'https://github.com/ggml-org/llama.cpp/releases/download/{SERVER_BUILD}/{SERVER_NAME}'
SERVER_SHA = 'cf07c1c112d709bd67e522017471de57ed0ec8bea031d732c5422351c07f65ac'
MODEL_REVISION = '6c541cd9ceb0f6ae60efb2c29fb597a498203db1'
MODEL_FILE = 'Hy-MT2-1.8B-Q4_K_M.gguf'
MODEL_URL = f'https://huggingface.co/tencent/Hy-MT2-1.8B-GGUF/resolve/{MODEL_REVISION}/{MODEL_FILE}'
MODEL_SHA = 'dc5f44fcf1fa496ee7ad725982c0c8c553a4de00259b53af84c4b89fb0c06699'


def download(url, path, sha):
    if path.is_file():
        with path.open('rb') as saved:
            if hashlib.file_digest(saved,'sha256').hexdigest() == sha:
                return
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        out = Path(tmp) / 'asset'
        subprocess.run(['curl','--fail','--location','--silent','--show-error','--retry','3',
                        '--connect-timeout','20','--max-time','1800','--output',str(out),url], check=True)
        with out.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest() != sha:
                raise ValueError(f'Unexpected checksum for {path.name}')
        os.replace(out,path)


@contextmanager
def local_server(threads):
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','amd64'):
        raise RuntimeError('The pinned server build requires Ubuntu x64. Elsewhere run a local Hy-MT2 server with --hymt-url.')
    cache = Path(os.getenv('XDG_CACHE_HOME') or Path.home()/'.cache')/'aihealth-translation'/'hymt2'
    cache.mkdir(parents=True,exist_ok=True)
    archive = cache / SERVER_NAME
    model = cache / MODEL_FILE
    download(SERVER_URL,archive,SERVER_SHA)
    download(MODEL_URL,model,MODEL_SHA)
    # Only the packages are cached. Each run executes files freshly extracted
    # from the verified archive; the port is bound to loopback for this job.
    with tempfile.TemporaryDirectory() as tmpdir:
        work = Path(tmpdir)
        with tarfile.open(archive,'r:gz') as tar:
            tar.extractall(work,filter='data')
        binary = next(work.rglob('llama-server'))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        with (work/'server.log').open('w+') as log:
            cmd = [str(binary),'-m',str(model),'--alias','Hy-MT2-1.8B','--host','127.0.0.1',
                   '--port',str(port),'-t',str(threads),'-c','12288','-np','3','--no-webui','--cache-ram','0']
            process = subprocess.Popen(cmd, stdout=log,stderr=subprocess.STDOUT,
                                       env={**os.environ,'LD_LIBRARY_PATH':str(binary.parent)})
            try:
                for _ in range(180):
                    if process.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(f'Local translation server exited: {log.read()[-1800:]}')
                    try:
                        with urlopen(base+'/health',timeout=3) as reply:
                            if reply.status==200:
                                break
                    except (OSError,HTTPError):
                        time.sleep(1)
                else:
                    raise RuntimeError('Local translation server did not start in time')
                yield HyMT(base,workers=3)
            finally:
                process.terminate()
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


class HyMT:
    def __init__(self,url,workers=3):
        from urllib.parse import urlsplit
        parsed=urlsplit(url)
        if parsed.scheme!='http' or parsed.hostname not in ('localhost','127.0.0.1','::1') or parsed.username or parsed.password:
            raise ValueError('Use a local Hy-MT2 server on loopback')
        self.base=url.rstrip('/')
        self.workers=workers

    def _one(self, source):
        instruction='将下面的英文学术文本完整、准确地译成简体中文，保留专业术语、数字、比较符号与置信区间。只输出译文。\n\n'
        request=Request(self.base+'/v1/chat/completions',data=json.dumps({
            'model':'Hy-MT2-1.8B','stream':False,'temperature':0.1,'seed':1234,'max_tokens':1800,
            'messages':[{'role':'user','content':instruction+source}],
        }).encode(),headers={'Content-Type':'application/json'})
        for attempt in range(3):
            try:
                with urlopen(request,timeout=600) as reply:
                    choice=json.load(reply)['choices'][0]
                break
            except HTTPError as err:
                if attempt==2 or err.code not in (429,502,503,504):
                    raise
            except (TimeoutError,ConnectionError,URLError):
                if attempt==2:
                    raise
            time.sleep(2**attempt)
        if choice.get('finish_reason') != 'stop':
            return '[INCOMPLETE]'
        return choice['message']['content'].strip()

    def translate(self, texts):
        chunks, owners=[],[]
        # Bound prompt + reply to each llama.cpp context slot; never truncate.
        for i,source in enumerate(texts):
            words=source.split()
            part=[]
            for word in words:
                part.append(word)
                if (len(part)>=120 and re.search(r'[.!?][")]*$',word)) or len(part)>=180:
                    chunks.append(' '.join(part))
                    owners.append(i)
                    part=[]
            if part:
                chunks.append(' '.join(part))
                owners.append(i)
        out=[[] for _ in texts]
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for i,value in zip(owners,pool.map(self._one,chunks)):
                out[i].append(value)
        return ['\n'.join(pieces) for pieces in out]
