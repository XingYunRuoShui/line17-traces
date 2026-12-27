"""Check screen ↔ key ↔ post-state alignment using only Python 3, FFmpeg and ffprobe."""
from pathlib import Path
from fractions import Fraction
import subprocess as sp, csv, json, shutil, sys

BASE = Path(__file__).resolve().parent
MANIFEST = json.loads((BASE/'manifest.json').read_text(encoding='utf8'))

def run(tool, *args):
    return sp.check_output([tool, '-v', 'error', *map(str, args)])

def check(track, full=True):
    folder = BASE/track['folder']
    ident = track['id']
    rows = [json.loads(t) for t in (folder/'frames.jsonl').read_text(encoding='utf8').splitlines()]
    keys = list(csv.DictReader((folder/'keys.csv').read_text().splitlines()))
    event_file = json.loads((folder/'events.json').read_text(encoding='utf8'))
    movie = folder/'screen.mp4'
    if len(rows) != track['frames'] or not movie.is_file():
        raise ValueError(f'{ident} expected {track["frames"]} samples and a movie')
    if full:
        out = json.loads(run('ffprobe','-select_streams','v:0','-show_entries',
            'stream=width,height,time_base,avg_frame_rate:frame=best_effort_timestamp',
            '-of','json',movie))
        v = out['streams'][0]
        tb = Fraction(v['time_base'])
        if (v['width'],v['height'],Fraction(v['avg_frame_rate'])) != (960,540,30):
            raise ValueError(f'{ident} invalid video geometry or fps')
        stamps = run('ffmpeg','-threads','3','-i',movie,'-vf',
            'crop=160:18:772:500,scale=16:1:flags=area,format=gray','-fps_mode','passthrough',
            '-f','rawvideo','pipe:1')
        if len(out['frames']) != len(rows) or len(stamps) != len(rows)*16:
            raise ValueError(f'{ident} video/sample count does not match')
    prev = {'x_cm':0,'v_cm_s':0,'stop':0,'score':0}
    changes, events, old_mask = [], [], 0
    def labels(mask):
        return [name for i,name in enumerate(('D','A','R','Space')) if mask&(1<<i)]
    for f, row in enumerate(rows):
        def require(condition,note):
            if not condition: raise ValueError(f'{ident} frame {f} - {note}')
        require(row['sample_id']==f"{MANIFEST['version']}/{MANIFEST['scene_id']}/{ident}/{f:04d}",'sample_id')
        require(row['frame']==f and row['pts']==[f,30],'row number / presentation time')
        if full:
            pts = int(out['frames'][f]['best_effort_timestamp'])*tb
            require(pts==Fraction(f,30),f'wrong video timestamp {pts}')
            bars = [int(luma<124) for luma in stamps[16*f:16*f+16]]
            require(bars[0]==1 and bars[-2:]==[0,1],'missing ticket registration marks')
            code = sum(bit<<(12-n) for n,bit in enumerate(bars[1:14]))
            require(code>>11 == ord(ident)-65 and code%2048==f,
                    f'picture belongs to track {code>>11} frame {code%2048}')
        mask = row['mask']
        require(0<=mask<16 and row['held']==labels(mask),'held')
        require(row['down']==labels(mask&~old_mask) and row['up']==labels(old_mask&~mask),'key transition')
        if mask!=old_mask:
            changes.append(dict(frame=str(f),pts=f'{f}/30',mask=str(mask),
                             down='+'.join(row['down']),up='+'.join(row['up'])))
        old_mask=mask
        require(row['before']=={k:prev[k] for k in ('x_cm','v_cm_s','stop','score')},'state continuity')
        a=row['after']
        points=0
        for e in a['events']:
            events.append({'frame':f,**e})
            if e['kind'] in ['given','perfect','range','speed']:
                require('Space' in row['down'],'door event but no Space rising edge')
                if e['kind']=='perfect':
                    points=120
                    require(abs(e['deltaCm'])<=35,'precision outside centre')
                elif e['kind']=='given':
                    points=100
                    require(35<abs(e['deltaCm'])<=145,'given outside delivery zone')
                elif e['kind']=='range':
                    require(abs(e['deltaCm'])>145,'early handoff actually in range')
                elif e['kind']=='speed':
                    require(abs(a['v_cm_s'])>35 and abs(e['deltaCm'])<=145,'speed rejection inconsistent')
        require(a['score']==prev['score']+points,'point delta')
        require(a['delivered']==sum(x>0 for x in a['receipts']),'receipt count')
        prev=a
    if changes!=keys or len(changes)!=track['changes']:raise ValueError(ident+' key edge file')
    if events!=event_file or events!=track['events']:raise ValueError(ident+' event index')
    if (prev['score'],prev['phase'],prev['delivered'])!=(track['score'],track['result'],track['delivered']):
        raise ValueError(ident+' end result')
    print(f"PASS {ident}  frames={len(rows)}  edges={len(keys)}  delivered={prev['delivered']}  "
          f"points={prev['score']}  {prev['phase']}")
    return len(rows)

if __name__=='__main__':
    full='--data-only' not in sys.argv
    if full and not (shutil.which('ffprobe') and shutil.which('ffmpeg')):
        sys.exit('Install ffmpeg and ffprobe or use --data-only for the record checks only.')
    print('FULL: video timestamps and ticket stamps + records' if full else 'DATA ONLY: video not decoded')
    count=sum(check(t,full) for t in MANIFEST['tracks'])
    if count!=MANIFEST['totalFrames']:raise ValueError('manifest sum')
    print(f'PASS {count} aligned records at 30 Hz'+(' with frame stamps' if full else ' (data only)'))
