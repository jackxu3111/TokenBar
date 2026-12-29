#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
dir=build/TokenBar.iconset
mkdir -p "$dir"
for n in 16 32 128 256 512; do
  sips -z "$n" "$n" Assets/TokenBar.png --out "$dir/icon_${n}x${n}.png" >/dev/null
  sips -z "$((n*2))" "$((n*2))" Assets/TokenBar.png --out "$dir/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns "$dir" -o build/TokenBar.icns
if [[ "${1:-}" == "--mac-only" ]]; then exit 0; fi
# Store PNG representations in the standard Windows ICO container.
python3 - <<'PY'
from pathlib import Path
from struct import pack
sizes=[16,32,64,128,256]
images=[Path('build/TokenBar.iconset/icon_'+name+'.png').read_bytes() for name in
        ('16x16','32x32','32x32@2x','128x128','256x256')]
offset=6+16*len(images)
with open('Assets/TokenBar.ico','wb') as out:
    out.write(pack('<HHH',0,1,len(images)))
    for n,image in zip(sizes,images):
        out.write(pack('<BBBBHHII',n%256,n%256,0,0,1,32,len(image),offset))
        offset+=len(image)
    out.write(b''.join(images))
PY
