"""Serve the preserved November 26 demo and its archived CSV results locally."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import argparse
import csv
import json

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / 'generated/关于两篇连接/06_自己复跑_01'


def payload(directory):
    fit = directory / '04_FDNA拟合'
    def rows(name):
        with (fit / name).open(encoding='utf-8-sig', newline='') as file:
            return list(csv.DictReader(file))
    return dict(metrics=rows('预测指标.csv'), degradation=rows('节点退化影响.csv'),
                observations=rows('输入_SE原文件.csv'),
                source=dict(directory=str(directory), execution='archived_results_no_refit'))


def main():
    parser = argparse.ArgumentParser(description='打开上周06案例的归档演示网页，不重新运行拟合')
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--archive', type=Path, default=DEFAULT)
    args = parser.parse_args()
    directory = args.archive.resolve()
    page = (directory / '07_展示网页/index.html').read_bytes()
    data = json.dumps(payload(directory), ensure_ascii=False, allow_nan=False).encode('utf-8')

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path in ('/', '/demo06', '/demo06/'):
                content, mime = page, 'text/html; charset=utf-8'
            elif path == '/demo06-data':
                content, mime = data, 'application/json; charset=utf-8'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'http://127.0.0.1:{args.port}/demo06 （读取归档结果，不重新拟合）', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
