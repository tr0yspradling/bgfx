"""Test the native recorder, measure motion on the raw frames and verify both H.264 clips."""
import argparse
import sys

from run_turns import COUNT, FPS, HEIGHT, HERE, SKIES, SOURCES, WIDTH, check_movie, turn_receipt
from experiment import build, experiment, read_json, require, run_command, sha256
from turn_analysis import analyze


def measure(dest,report):
    root,turns=turn_receipt(report['request']['turns'])
    report.update(turns_sha256=sha256(root/'turns.json'),probe=turns['probe'],package=turns['package'])
    libs=[arg for name in ['Foundation','AVFoundation','CoreVideo','CoreMedia','CoreGraphics']
          for arg in ('-framework',name)]
    movie=build(dest,report,'movie',[HERE/'movie_macos.mm'],flags=['-fobjc-arc','-mmacosx-version-min=15.0'],
                libs=libs)
    for name,extra in [('movie_macos',[movie]),('turn_analysis',[])]:
        run_command(dest,report,'test-'+name,[sys.executable,'-B',HERE/f'test_{name}.py',*extra,'-v'])
    folder=dest/'material-review'
    folder.mkdir()
    for sky in SKIES:
        raw=root/'frames'/f'{sky}.bgra'
        mp4=folder/f'{sky}.mp4'
        motion=analyze(raw,folder,sky,WIDTH,HEIGHT,count=COUNT)
        require(motion['wrap_checked'] and not motion['failures'],'motion failed')
        command=[movie,raw,mp4,*map(str,(WIDTH,HEIGHT,COUNT,FPS))]
        stats=read_json(run_command(dest,report,sky,command))
        check_movie(stats,mp4.stat().st_size)
        require(sha256(raw)==turns['files'][raw.name],'input changed during encoding')
        report[sky]=dict(motion=motion,encoding=stats)
    report['files']={p.name:sha256(p) for p in sorted(folder.iterdir())}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--turns',required=True)
    args=p.parse_args()
    inputs=[*SOURCES,*[HERE/f for f in ('movie_macos.mm','test_movie_macos.py','turn_analysis.py',
                                        'test_turn_analysis.py','run_movies.py')]]
    sys.exit(experiment(args.run,'M3-T10','ENV-04','movies.json',inputs,vars(args),measure,level='E3'))
