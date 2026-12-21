"""M2-T01. Check closed forms and cross-check angular terms using independent decimal arithmetic."""
import argparse
from decimal import Decimal, localcontext
import math
from pathlib import Path
import sys

from experiment import build, experiment, finite, read_json, require, run_command, save

PI = Decimal('3.1415926535897932384626433832795028841971693993751058209749445923078164')
CONTROLS = {"sign-flipped incidence", "excess energy", "incorrect linear alpha peak", "cosine inside BRDF"}
BOUNDS = {
    "normal dielectric": (0.04,1e-6), "normal card": (0.18,0.0018), "reciprocity relative": (0,1e-4),
    "negative component minimum": (0,0), "invalid": (0,0), "samples": (5808,0),
    "rough white single integral": (1-math.log(2),0.0005), "squared mapping": (0.25,0),
    "unit conductor": (1,1e-12), "conductor diffuse": (0,0), "peak directional reflectance": (0.501,0.501),
    "horizon": (0,0), "negative geometric incidence": (0,0), "negative shading incidence": (0,0),
}
CLOSE_ABS, CLOSE_REL = 5e-13, 5e-9
SOURCE = Path("tests/pbr/reference")


def predictions(irradiance, metal, roughness, color, multi, v, l, view, light, avg):
    """Use separate Smith Lambda factors, an explicit geometric denominator and reflectance deficits."""
    with localcontext() as ctx:
        ctx.prec = 64
        def number(x):
            return Decimal(str(x))
        def unit(a):
            length = sum(number(x)**2 for x in a).sqrt()
            return [number(x)/length for x in a]
        v, l = unit(v), unit(l)
        if min(v[2],l[2]) <= 0:
            return [0.0]*3
        h = unit([a+b for a,b in zip(v,l)])
        theta = sum(x*y for x,y in zip(v,h))
        alpha2 = max(number(roughness),number('.06'))**4
        density = alpha2 / (PI*(1+(alpha2-1)*h[2]**2)**2)
        def masking(z):
            return ((1+alpha2*(1/(z*z)-1)).sqrt()-1)/2
        visibility = 1/(1+masking(v[2])+masking(l[2]))/(4*v[2]*l[2])
        color,metal = number(color),number(metal)
        a,b = map(number,avg)
        loss = 1-a-b

        def endpoint(f0,albedo):
            gain = ((1+20*f0)/21) if multi else Decimal(0)
            k = gain**2*(a+b)/(1-gain*loss) if gain else Decimal(0)
            def budget(row):
                x,y = map(number,row)
                deficit = 1-x-y
                return deficit, (1-k)*deficit+x*(1-f0)
            dv,bv = budget(view)
            dl,bl = budget(light)
            _,mean = budget(avg)
            spec = density*visibility*(f0+(1-f0)*(1-theta)**5)
            return (spec, k*dv*dl/(PI*loss) if loss else Decimal(0),
                    albedo*bv*bl/(PI*mean) if mean else Decimal(0))
        dielectric = endpoint(number('.04'),color)
        conductor = endpoint(color,Decimal(0))
        return [float(number(irradiance)*l[2]*(d*(1-metal)+c*metal)) for d,c in zip(dielectric,conductor)]


def compare(reference, actual):
    require(len(actual) == len(reference) > 0, "angular coverage")
    peak = relative = 0.0
    worst = None
    for i,(row, measured) in enumerate(zip(reference,actual)):
        require(len(row) == len(measured) == 3, "missing terms")
        for component,(wanted, real) in enumerate(zip(row,measured)):
            diff = abs(finite(real)-finite(wanted))
            if diff > peak:
                peak, worst = diff,[i,component]
            if wanted > 0:
                relative = max(relative, diff/wanted)
            require(real >= 0 and diff <= max(CLOSE_ABS,CLOSE_REL*wanted),
                    f"case {i}, term {component}, expected {wanted}, observed {real}")
    return dict(rows=len(actual), maximum_absolute=peak, maximum_relative=relative, worst=worst)


def samples():
    # The pairs below test the algebra. Measured directional integrals belong to T02.
    views = ((1,1),(.6,.28),(.28,.6),(.07,.12),(.0001,.0001),(.0001,.7),(.8,-.4))
    for v,l in views:
        for axis in ((1,0), (0,-1), (-1,0)):
            for roughness in (0, .05999, .06, .06001, .23, .65, 1):
                for metal,color in ((0,.18),(.37,.68),(1,0),(1,1)):
                    for multi in (False, True):
                        x = math.sqrt(1-l*l)
                        yield (3.0,metal,roughness,color,multi,(math.sqrt(1-v*v),0,v),
                               (x*axis[0],x*axis[1],l),(.51,.24),(.66,.04),(.68,.06))


def audit(doc):
    require(doc["revision"] == 1 and doc["passed"] is True and doc["failures"] == 0, "analytical tests")
    rows = {c["name"]: c for c in doc["checks"]}
    require(len(rows) == len(doc["checks"]) == 61 and CONTROLS | BOUNDS.keys() <= rows.keys(),
            "incomplete case list")
    for key,c in rows.items():
        observed, target, tolerance = (finite(c[k]) for k in ("observed","expected","absoluteTolerance"))
        accepted = abs(observed-target) <= tolerance
        require(tolerance >= 0 and c["accepted"] is accepted and accepted != (key in CONTROLS)
                and c["negativeControl"] is (key in CONTROLS) and c["passed"] is True, key)
        if key in BOUNDS:
            expected, limit = BOUNDS[key]
            require(abs(observed-expected) <= limit and tolerance <= limit, key)
    return rows


def measure(dest,report):
    cases = list(samples())
    save(dest/"angular.json", dict(cases=cases, channels=["single","multiple","diffuse"]))
    lines = dest/"angular.in"
    with lines.open("x") as f:
        for I,m,r,c,enabled,v,l,av,al,mean in cases:
            print(I,m,r,c,int(enabled),*v,*l,*av,*al,*mean,file=f)
    reference = [predictions(*case) for case in cases]
    save(dest/"expected.json",reference)
    report["angular"] = {}
    report["measurements"] = {}
    for mode in ("debug","release","sanitize"):
        test = build(dest,report,mode,[SOURCE/"analytical.cpp"],mode=mode)
        doc = read_json(run_command(dest,report,mode,[test]))
        audit(doc)
        report["measurements"][mode] = doc
        check = build(dest,report,"angular-"+mode,[SOURCE/"angular.cpp"],mode=mode)
        result = run_command(dest,report,"angular-"+mode,[check],stdin=lines)
        values = [list(map(float,row.split())) for row in result.splitlines()]
        report["angular"][mode] = compare(reference,values)
    report["rejected"] = []
    for name,incorrect in (("all-zero",[[0,0,0]]*len(cases)),("shifted",values[1:]+values[:1]),
                           ("term-swap",[row[::-1] for row in values])):
        try:
            compare(reference,incorrect)
        except ValueError:
            report["rejected"].append(name)
        else:
            raise ValueError(f"missed {name}")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args=parser.parse_args()
    inputs=["tests/pbr/m2/run_analytical.py",*(str(SOURCE/k) for k in ("brdf.h","analytical.cpp","angular.cpp"))]
    request=dict(precision="IEEE binary64 vs 64 significant decimal digits", seed=None,
                 fixture="synthetic directional coefficients, both scattering modes, flat geometric normal",
                 terms=["single","multiple","diffuse"], formula="rendering-model.md",
                 absolute=CLOSE_ABS,relative=CLOSE_REL,bounds=BOUNDS,controls=sorted(CONTROLS))
    return experiment(args.run_id,"M2-T01","BRDF-01","brdf-tests.json",inputs,request,measure)


if __name__=="__main__":
    sys.exit(main())
