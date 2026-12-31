"""Build a portable x64 Windows distribution using the .NET SDK and Python 3."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile
import os

root = Path(__file__).resolve().parents[1]
os.chdir(root)
cache = root / 'build/deps'
cache.mkdir(parents=True, exist_ok=True)
out = root / 'build/TokenBar-win-x64'
if out.exists():
    shutil.rmtree(out)
out.mkdir()

def extract(name, url, expected, destination):
    archive = cache / name
    if not archive.exists():
        tmp = archive.with_suffix('.part')
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError('Unexpected SHA-256 for ' + name)
    with zipfile.ZipFile(archive) as package:
        package.extractall(destination)

extract('net.zip', 'https://api.nuget.org/v3-flatcontainer/microsoft.netframework.referenceassemblies.net48/1.0.3/microsoft.netframework.referenceassemblies.net48.1.0.3.nupkg',
        '8a7e348538e7eb91351696911689f49e3d4f63f8bab517432bbe159b8b1104a2', cache)
extract('python.zip', 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip',
        '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964', out/'runtime')
extract('tz.zip', 'https://files.pythonhosted.org/packages/0a/66/9a06c2227fedfd4919f0eaaa8b94377d9730882a7e4f95823c9a331ab5e1/tzdata-2026.6-py2.py3-none-any.whl',
        '0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec', out/'runtime')
sdk = subprocess.check_output(['dotnet','--list-sdks'],text=True).strip().splitlines()[-1]
compiler = Path(sdk.split('[',1)[1].rstrip(']'))/sdk.split()[0]/'Roslyn/bincore/csc.dll'
refs = cache/'build/.NETFramework/v4.8'
assemblies = ['mscorlib','System','System.Core','System.Drawing','System.Windows.Forms','System.Web.Extensions','System.Net.Http','WindowsBase','PresentationCore','PresentationFramework','System.Xaml','System.Xml']
subprocess.run(['dotnet',str(compiler),'-nologo','-nostdlib+','-noconfig','-target:winexe','-platform:x64',
    '-optimize+','-deterministic+','-utf8output','-win32icon:Assets/TokenBar.ico','-win32manifest:Windows/app.manifest',
    '-resource:Windows/Controls.xaml,TokenBar.Controls.xaml',
    '-out:'+str(out/'TokenBar.exe'),*['-r:'+str(refs/(a+'.dll')) for a in assemblies],
    *map(str,sorted(Path('Windows').glob('*.cs')))],check=True)
for f in ('collect.py','projects.py','remote.py','remote_agent.py','agent_catalog.py','builtin_prices.json','README.md','LICENSE','NOTICE.md'):
    shutil.copy(f,out)
docs_out = out/'docs'
docs_out.mkdir(exist_ok=True)
shutil.copy('docs/remote-servers.md', docs_out)
# The embeddable runtime isolates module search paths. Keep sibling imports inside runtime.
for f in ('collect.py','projects.py','remote.py','remote_agent.py','agent_catalog.py','builtin_prices.json'):
    shutil.copy(f,out/'runtime')
icons = out/'Icons'
icons.mkdir()
for directory in ('Windows/Icons','Icons'):
    for file in Path(directory).glob('*.png'):
        shutil.copy(file, icons)
shutil.copy('Icons/LICENSE',icons)
shutil.copy('Assets/TokenBar.png',icons)
zones = (out/'runtime/tzdata/zones').read_text(encoding='utf8').splitlines()
(out/'zones.txt').write_text('\n'.join(sorted(set(zones))),encoding='utf8')
subprocess.run([sys.executable, '-IB', 'package_release.py', str(out)], check=True)
