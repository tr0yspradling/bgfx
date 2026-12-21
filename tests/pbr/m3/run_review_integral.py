"""Compare selected measured normals and their actual environment-only HDR samples."""
import argparse
import sys
from run_review import HERE, INPUTS, OBJECTS, SKIES, receipt
from experiment import experiment, require, run_command, sha256
from review_integral import compare, SOURCES


def measure(dest,report):
    run=report['request']['study']
    root,study=receipt(run)
    report.update(study_sha256=sha256(root/'review.json'),package=study['package'])
    run_command(dest,report,'selection',[sys.executable,'-B',HERE/'test_review_integral.py','-v'])
    images=root/'material-review'
    samples=images/'subsamples.rgba32f'
    files=study['files']
    require(sha256(samples)==files['studio-normals']['subsamples'],'changed normals')
    paths={sky:images/f'{sky}-environment.exr' for sky in SKIES}
    for sky,path in paths.items():
        require(sha256(path)==files[sky+'-environment']['exr'],'changed '+sky)
    compare(dest,report,samples,paths,OBJECTS)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('--study',required=True)
    args=p.parse_args()
    src=[*INPUTS,*SOURCES,HERE/'run_review_integral.py']
    sys.exit(experiment(args.run,'M3-T10','ENV-03','comparison.json',src,vars(args),measure,level='E3'))
