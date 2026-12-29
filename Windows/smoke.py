"""Run the released GUI on a disposable Windows profile with one synthetic session."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import tempfile

app = Path(__file__).resolve().parents[1] / 'build/TokenBar-win-x64'
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    env = dict(os.environ, USERPROFILE=temp, LOCALAPPDATA=str(root / 'Local'),
               APPDATA=str(root / 'Roaming'), HOME=temp, TOKENBAR_ARCHIVE_INDEX='', TOKENBAR_AGY_DIR='')
    logs = root / '.claude/projects/demo'
    logs.mkdir(parents=True)
    record = dict(type='assistant', timestamp=dt.datetime.now(dt.timezone.utc).isoformat(),
                  sessionId='synthetic',message=dict(id='demo',model='demo-model',
                  usage=dict(input_tokens=1000,output_tokens=500)))
    (logs/'example.jsonl').write_text(json.dumps(record)+'\n', encoding='utf-8')
    data = json.loads(subprocess.check_output([str(app/'runtime/python.exe'),'-IB','collect.py','Asia/Shanghai'],
                                               cwd=app,env=env,timeout=30))
    assert len(data['rows']) == 1 and sum(data['rows'][0][5:9]) == 1500
    settings = root / 'Local/TokenBar'
    (settings / 'options.json').write_text(json.dumps(dict(zone='UTC', chinese='1', cost='1', fx='7.25')))
    (settings / 'prices.json').write_text(json.dumps({'bad': [1], 'valid': [1, 2, 3, 4]}))
    views = ('compact', 'expanded', 'settings', 'zone', 'prices')
    for name in views:
        (app.parent / (name+'-windows.png')).unlink(missing_ok=True)
    subprocess.run([str(app/'TokenBar.exe'),'--smoke'],check=True,env=env,cwd=app,timeout=45)
    for name in views:
        image = app.parent / (name+'-windows.png')
        assert image.stat().st_size > 1500, image
    print('Windows dashboard read 1,500 synthetic tokens and rendered five views.')
