#!/usr/bin/env python3
"""Extract a user ROM in an isolated workspace without reusing decoded story/assets."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from extract_route import inventory, main_scenario, overlay_ids, picture_ids, resolve

ROOT=Path(__file__).resolve().parents[2]
SUPPORTED_SHA1='4c8f357bd86f9ed909d6a89afb0dbe74913fb333'


def prepare(rom_path,output,decode,later_plays=False,main_only=False,endings=()):
    """main_only: the route.json of the main scenario alone with the ways to `endings` (end nodes;
    extract_route.main_scenario), the branches it leaves out under `left_out_branches`."""
    raw=rom_path.read_bytes()
    data=raw[512:] if len(raw)==0x300200 else raw
    if len(data)!=0x300000 or hashlib.sha1(data).hexdigest()!=SUPPORTED_SHA1:
        raise ValueError('Unsupported ROM revision; expected the documented SFC source SHA1')
    output.mkdir(parents=True,exist_ok=False)
    tools=output/'tools';tools.mkdir()
    provenance={}
    for source in sorted((decode/'tools').glob('*.py')):
        shutil.copy2(source,tools/source.name);provenance[source.name]=hashlib.sha256(source.read_bytes()).hexdigest()
    (output/'original.smc').write_bytes(data)
    charmap=output/'out/gfx/font/charmap';charmap.mkdir(parents=True)
    # Body rendering uses original glyph IDs, never Unicode annotations.
    (charmap/'charmap_by_code.json').write_text('{}\n')
    logs=output/'logs';logs.mkdir()
    report=dict(source_sha1=SUPPORTED_SHA1,source_sha256=hashlib.sha256(data).hexdigest(),header_removed=len(raw)!=len(data),tools=provenance,stages=[])
    def run(script,*args):
        print(f'Extract: {script}',flush=True)
        with (logs/f'{script}.log').open('w') as log:
            subprocess.run([sys.executable,str(tools/script),*map(str,args)],cwd=output,stdout=log,stderr=subprocess.STDOUT,check=True)
        report['stages'].append(script)
        (output/'source-manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    try:
        run('export_font.py')
        run('export_scenario_ir.py')
        ir=json.loads((output/'docs/scenario/scenario_ir_v000.json').read_text())
        route=resolve(ir,json.loads((ROOT/'data/routes/early-solution.json').read_text()),later_plays)
        if main_only:
            route,left=main_scenario(route,endings);route['left_out_branches']=left
        route_dir=output/'route';route_dir.mkdir()
        (route_dir/'route.json').write_text(json.dumps(route,ensure_ascii=False,indent=2)+'\n')
        (route_dir/'inventory.json').write_text(json.dumps(inventory(route),indent=2)+'\n')
        run('decompress_backgrounds.py')
        # The overlay pictures ($1037) are not pictures of their own: the MD conversion reads them
        # to build the second state of the picture they blink over.
        ids=sorted(set(picture_ids(route))|set(overlay_ids(route)))
        run('render_backgrounds.py',*[f'{i:02x}' for i in ids])
        run('decompress_silhouettes.py')
        run('render_silhouettes.py')
        report['status']='passed'
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:(output/'source-manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return output


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rom',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--decode',type=Path,default=ROOT/'decoder');a=p.parse_args();prepare(a.rom.resolve(),a.output.resolve(),a.decode.resolve())
