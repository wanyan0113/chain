"""Serve an owned presentation snapshot and optional fitted-model point queries."""
from pathlib import Path
import hashlib,re
import json
from urllib.parse import urlsplit,parse_qs
from fdna.formation_source import parse,require

STATIC=Path(__file__).resolve().parent


class Presentation:
    def __init__(self,directory):
        root=Path(directory).resolve();manifest=parse((root/'manifest.json').read_bytes())
        require({'data.json','sources.json'}<=set(manifest),'incomplete presentation bundle')
        self.files={}
        for name,expected in manifest.items():
            require(name in ('data.json','sources.json','interactive-model.json') or re.fullmatch(r'candidates-[A-Za-z0-9_-]+\.json',name),
                    'unsupported presentation file')
            path=root/name
            require(not path.is_symlink() and path.resolve().parent==root,'presentation file escapes directory')
            value=path.read_bytes()
            require(hashlib.sha256(value).hexdigest()==expected,'presentation snapshot changed: '+name)
            self.files[name]=value
        data=parse(self.files['data.json'])
        require(data['format_version']=='formation-presentation-1.0' and data['integrity']['complete']
                and data['integrity']['verified'] and not data['integrity']['blockers'],'unaccepted presentation data')
        self.interactive=None
        if 'interactive' in data:
            from fdna.interactive_propagation import InteractivePropagation
            require('interactive-model.json' in self.files,'missing interactive model')
            self.interactive=InteractivePropagation(parse(self.files['interactive-model.json']),data['run_id'])

    def get(self,path):
        url=urlsplit(path);path=url.path
        if path in ('/presentation/point','/presentation/curve'):
            if self.interactive is None:return 404,b'Interactive model unavailable','text/plain; charset=utf-8'
            try:
                query=parse_qs(url.query,keep_blank_values=True,strict_parsing=True)
                expected={'task','model','group','role','se'} if path.endswith('/point') else {'task','model','group'}
                require(set(query)==expected and all(len(v)==1 for v in query.values()),'invalid interactive query')
                q={k:v[0] for k,v in query.items()}
                result=(self.interactive.point(q['task'],q['model'],q['group'],q['role'],float(q['se'])) if path.endswith('/point')
                    else self.interactive.curve(q['task'],q['model'],q['group']))
                return 200,json.dumps(result,ensure_ascii=False,allow_nan=False).encode('utf-8'),'application/json; charset=utf-8'
            except (ValueError,KeyError,TypeError) as exc:
                return 400,json.dumps(dict(error=str(exc)),ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8'
        static={'/':('formation_presentation.html','text/html; charset=utf-8'),
                '/presentation/app.js':('formation_presentation.js','text/javascript; charset=utf-8'),
                '/presentation/propagation.js':('formation_propagation.js','text/javascript; charset=utf-8'),
                '/presentation/task-details.js':('formation_task_details.js','text/javascript; charset=utf-8'),
                '/presentation/style.css':('formation_presentation.css','text/css; charset=utf-8')}
        if path in static:
            name,mime=static[path];return 200,(STATIC/name).read_bytes(),mime
        prefix='/presentation/'
        if path.startswith(prefix) and path[len(prefix):] in self.files:
            return 200,self.files[path[len(prefix):]],'application/json; charset=utf-8'
        return 404,b'Not found','text/plain; charset=utf-8'
