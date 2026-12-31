"""Run the released GUI on a disposable Windows profile with one synthetic session."""
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

app = Path(__file__).resolve().parents[1] / 'build/TokenBar-win-x64'
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    env = dict(os.environ, USERPROFILE=temp, LOCALAPPDATA=str(root / 'Local'),
               APPDATA=str(root / 'Roaming'), HOME=temp, TOKENBAR_AGY_DIR='', TOKENBAR_SMOKE_STATUS='1')
    # Keep cwd outside system Temp so project path normalization accepts it.
    project_dir = app / 'smoke-fixture-repo'
    if project_dir.exists():
        shutil.rmtree(project_dir)
    (project_dir / '.git').mkdir(parents=True)
    try:
        logs = root / '.claude/projects/demo'
        logs.mkdir(parents=True)
        record = dict(type='assistant', timestamp=dt.datetime.now(dt.timezone.utc).isoformat(),
                      sessionId='synthetic', cwd=str(project_dir),
                      message=dict(id='demo',model='demo-model',
                      usage=dict(input_tokens=1000,output_tokens=500)))
        (logs/'example.jsonl').write_text(json.dumps(record)+'\n', encoding='utf-8')
        data = json.loads(subprocess.check_output([str(app/'runtime/python.exe'),'-IB','collect.py','Asia/Shanghai'],
                                                   cwd=app,env=env,timeout=60))
        assert len(data['rows']) == 1 and sum(data['rows'][0][5:9]) == 1500
        pid = data['rows'][0][11]
        assert len(pid) == 16 and all(c in '0123456789abcdef' for c in pid), data['rows'][0]
        assert pid in data['projects'] and data['projects'][pid]['name'] == 'smoke-fixture-repo', data['projects']
        settings = root / 'Local/TokenBar'
        status = [str(app/'runtime/python.exe'), '-IB', 'collect.py', '--status', '--json']

        def read_status():
            return json.loads(subprocess.check_output(status, cwd=app, env=env, timeout=5))

        assert read_status() == {'state': 'uninitialized', 'stale': True}
        (settings / 'options.json').write_text(json.dumps(dict(zone='UTC', chinese='1', cost='1', fx='7.25')))
        (settings / 'prices.json').write_text(json.dumps({'bad': [1], 'valid': [1, 2, 3, 4]}))
        views = ('compact', 'expanded', 'settings', 'floating', 'zone', 'prices', 'remotes', 'projects', 'project-focus', 'projects-pinned', 'project-manager', 'report', 'cache')
        annual_sizes = {f'annual-{i}': (720, 760) for i in range(1, 6)}
        annual_sizes['annual-poster'] = (960, 1200)
        views += tuple(annual_sizes)
        for name in views:
            (app.parent / (name+'-windows.png')).unlink(missing_ok=True)
        subprocess.run([str(app/'TokenBar.exe'),'--smoke'],check=True,env=env,cwd=app,timeout=60)
        summary = read_status()
        assert summary['state'] == 'ok' and not summary['stale'] and summary['timezone'] == 'Asia/Shanghai'
        assert summary['today_tokens'] == summary['week_tokens'] == 1500
        assert abs(summary['today_cost_usd'] - .002) < 1e-9 and abs(summary['week_cost_usd'] - .002) < 1e-9
        for name in views:
            image = app.parent / (name+'-windows.png')
            assert image.stat().st_size > 1500, image
            if name in annual_sizes:
                with image.open('rb') as stream:
                    header = stream.read(24)
                assert header[:8] == b'\x89PNG\r\n\x1a\n' and header[12:16] == b'IHDR', image
                assert struct.unpack('>II', header[16:24]) == annual_sizes[name], image
    finally:
        shutil.rmtree(project_dir, ignore_errors=True)
    print(f'Windows dashboard read 1,500 synthetic tokens across 1 project and rendered {len(views)} views.')
