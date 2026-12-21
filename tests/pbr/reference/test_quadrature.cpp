// Independent angular measure checks. A missing cosine, missed peak or
// lost reflection Jacobian must be visible before using an integrated row.
#include "quadrature.h"
#include <cstdio>

int main()
{
    using namespace reference;
    int failures = 0;
    auto expect = [&](const char* label, double x, double wanted, double limit, bool reject=false) {
        const bool good = std::isfinite(x) && ((std::abs(x-wanted) <= limit) != reject);
        failures += !good;
        std::printf("%s\t%.17g\t%.17g\t%.9g\t%s\t%s\n",label,x,wanted,limit,
            reject ? "reject" : "accept", good ? "pass" : "fail");
    };
    for (unsigned seed : {37191u,193871u})
    {
        const auto u = rule(512,seed), z = rule(512,seed+1);
        for (int power : {0,1,2,8,15,25})
        {
            double value = 0;
            for (auto [x,w] : u)
                value += w*std::pow(x,power);
            expect("unit interval polynomial",value,1./(1+power),1e-13);
        }
        for (double r : {0.,0.06,0.48,1.})
        {
            for (double v : {0.,1e-8,0.001,0.1,0.6,1.})
            {
                const auto x = slopes(r,v,u,z);
                expect("Lambert normalization",x.lambert,1,0.0001);
                expect("missing cosine",x.solidAngle/pi,1,0.0001,true);
                expect("solid angle of upper hemisphere",x.solidAngle,2*pi,0.001);
                expect("missing half-vector Jacobian",x.solidAngle/4,2*pi,0.001,true);
                expect("A+B physical",x.basis.energy(),0.5,0.5000000005);
                if (v == 0)
                    expect("one-sided horizon",x.basis.energy(),1,1e-10);
                if (v == 1 && r == 1)
                {
                    expect("rough white",x.basis.energy(),1-std::log(2.),1e-10);
                    expect("twice attenuated",x.basis.energy()/4,1-std::log(2.),0.0005,true);
                }
                if (v == 1 && r <= 0.06)
                    expect("sharp normal",x.basis.energy(),1,0.00003);
            }
        }
        const auto avg = average(1.,rule(128,seed),rule(128,seed+1),rule(128,seed+2));
        // For alpha=1, E(v)=1-v*log(1+1/v). Direct integration gives
        // Ebar = 4*(1-log(2))/3. Check independently of the normal value.
        expect("rough mean",avg.energy(),4*(1-std::log(2.))/3,2e-6);
        expect("normal instead of mean",1-std::log(2.),avg.energy(),0.001,true);
    }
    return failures > 0;
}
