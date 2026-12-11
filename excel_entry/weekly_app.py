"""Independent capability-analysis site; shares calculation engines only."""
import argparse
from http.server import HTTPServer
import re
from urllib.parse import urlsplit

from .app import Handler, ROOT


class WeeklyHandler(Handler):
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/recovery-fdna' or path.startswith('/recovery-fdna/'):
            from .recovered_fdna_lab import get
            return self.send(*get(path))
        if path=='/physical-input' or path.startswith('/physical-input/'):
            from .physical_candidates_lab import get
            return self.send(*get(path))
        files={'/':('weekly_analysis.html','text/html; charset=utf-8'),
               '/app.js':('weekly_analysis.js','text/javascript; charset=utf-8'),
               '/style.css':('weekly_analysis.css','text/css; charset=utf-8')}
        if path in files:
            name,mime=files[path]
            return self.send(200,(ROOT/'excel_entry'/name).read_bytes(),mime)
        if path=='/analysis/config':
            content=(ROOT/'excel_entry/edge_analysis_lab.html').read_text(encoding='utf8')
            content=re.sub(r'<nav>.*?</nav>','<nav><a href="/">← 能力依赖网分析</a><a href="/physical-input">装备／成员输入</a></nav>',content,count=1,flags=re.S)
            return self.send(200,content.encode('utf8'),'text/html; charset=utf-8')
        if path.startswith(('/experiment-lab/edge-analysis','/experiment-lab/api/jobs/')):
            return super().do_GET()
        return self.send(404,b'Not found','text/plain')

    def do_POST(self):
        path=urlsplit(self.path).path
        if path in ('/recovery-fdna/api/import','/recovery-fdna/api/evaluate','/recovery-fdna/api/compare'):
            from .recovered_fdna_lab import post
            return post(self,path)
        if urlsplit(self.path).path in ('/physical-input/api/preview','/physical-input/api/chains','/physical-input/api/optimize','/physical-input/api/intake','/physical-input/api/scoping','/physical-input/api/scoped-owl','/physical-input/api/screening','/physical-input/api/migration','/physical-input/api/entry'):
            from .physical_candidates_lab import post
            return post(self,chains=urlsplit(self.path).path.endswith('/chains'),optimization=urlsplit(self.path).path.endswith('/optimize'),intake=urlsplit(self.path).path.endswith('/intake'),scoping=urlsplit(self.path).path.endswith('/scoping'),scoped_owl=urlsplit(self.path).path.endswith('/scoped-owl'),screening=urlsplit(self.path).path.endswith('/screening'),migration=urlsplit(self.path).path.endswith('/migration'),entry=urlsplit(self.path).path.endswith('/entry'))
        if urlsplit(self.path).path not in ('/experiment-lab/edge-analysis/api/run','/experiment-lab/edge-analysis/api/preview'):
            return self.send(404,b'Not found','text/plain')
        return super().do_POST()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8878)
    args=parser.parse_args()
    server=HTTPServer(('127.0.0.1',args.port),WeeklyHandler)
    print(f'能力依赖网独立页面：http://127.0.0.1:{args.port} ，按 Ctrl+C 停止。',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()


if __name__=='__main__':main()
