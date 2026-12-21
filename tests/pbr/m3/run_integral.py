"""M3-T09. Record repeatable raw CPU quadrature. The comparison checks convergence before use."""
import argparse
from pathlib import Path
import sys

from bimg_host import BGFX
from experiment import (build,experiment,require,run_command,sha256,verify,read_json,location)
from integral_cases import (patches,emit,read_samples,limits,AREA,SEEDS,COUNTS,MATERIALS)
from reference_sky import serialize
from skies import fields

HERE=Path('tests/pbr/m3')
REF=Path('tests/pbr/reference')
CASES=[HERE/name for name in ('bimg_host.py','skies.py','sky_cases.py','reference_sky.py',
                               'rotation_cases.py','integral_cases.py')]
CASES += [REF/name for name in ('brdf.h','sky.h')]
SOURCES=CASES+[HERE/name for name in ('run_integral.py','test_reference_sky.py','test_integral.py')]
SOURCES += [REF/name for name in ('quadrature.h','test_sky.cpp','sky_single.h','sky_wide.h',
                                   'test_sky_single.cpp','test_sky_wide.cpp','sky_integral.cpp')]


def setup(sky):
    items=patches(sky)
    return dict(sky=sky,limit=limits[sky],names=[p.name for p in items],materials=MATERIALS,
                seeds=SEEDS,samples_per_domain=COUNTS,field=fields()[sky])


def measured(run,sky):
    dest=location('M3',run)
    r=read_json((dest/'integral.json').read_text())
    verify(BGFX,dest/'sources.zip',r['archive'])
    require(r['result']=='pass' and r['task']=='M3-T09' and r['run']==run
            and r['request']['settings']==setup(sky),'wrong CPU reference')
    items=patches(sky)
    require((dest/'field').read_text()==serialize(fields()[sky])
            and (dest/'directions').read_text()==emit(items)
            and sha256(dest/'raw.stdout')==r['processes']['raw']['stdout'],'changed CPU inputs or measurements')
    return read_samples((dest/'raw.stdout').read_text(),AREA*len(items)),sha256(dest/'integral.json')


def measure(dest,report):
    options=report['request']
    sky=options['sky']
    items=patches(sky)
    field=dest/'field'
    field.write_text(serialize(fields()[sky]))
    cases=dest/'directions'
    cases.write_text(emit(items))
    report['field_digest']=sha256(field)
    report['directions_digest']=sha256(cases)

    for suite in ('test_sky','test_sky_single','test_sky_wide','sky_integral'):
        program=build(dest,report,suite,[REF/(suite+'.cpp')])
        if suite in ('test_sky','sky_integral'):
            driver='test_reference_sky.py' if suite=='test_sky' else 'test_integral.py'
            run_command(dest,report,suite+'-tests',[sys.executable,'-B',HERE/driver,program,'-v'])
        else:
            argv=[program,field] if suite=='test_sky_single' else [program]
            run_command(dest,report,suite+'-tests',argv)
    text=run_command(dest,report,'raw',[program,field,cases,str(options['workers'])],timeout=14400)
    samples=read_samples(text,len(items)*AREA)
    report.update(directions=samples.shape[1],refinements=2,independent_final_partitions=2,
                  scope='Raw integration only. Require convergence and second-method comparison before use.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('--sky',required=True,choices=limits)
    parser.add_argument('--workers',type=int,default=10,choices=range(1,33))
    req=vars(parser.parse_args())
    req.update(settings=setup(req['sky']))
    sys.exit(experiment(req['run'],'M3-T09','ENV-03','integral.json',SOURCES,req,measure))
