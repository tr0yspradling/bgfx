#include "brdf.h"
#include <cstdio>
int main()
{
    using namespace reference;
    double I, m, r, c;
    Vec v, l;
    int enabled;
    Basis view, light, mean;
    for (;;)
    {
        const int n = std::scanf("%lf%lf%lf%lf%d %lf%lf%lf %lf%lf%lf %lf%lf %lf%lf %lf%lf",
            &I,&m,&r,&c,&enabled,&v.x,&v.y,&v.z,&l.x,&l.y,&l.z,
            &view.a,&view.b,&light.a,&light.b,&mean.a,&mean.b);
        if (n == EOF)
            return 0;
        if (n != 17)
            return 2;
        const Vec up{0,0,1};
        const auto g = geometry(up,up,v,l);
        if (!g.lit())
        {
            if (g.status != Status::backFacing)
                return 3;
            std::puts("0 0 0");
            continue;
        }
        auto terms = evaluate(c,m,kernel(r,g.v,g.l,g.h,g.t),view,light,mean,enabled != 0);
        const double scale = I*g.l;
        std::printf("%.17g %.17g %.17g\n",scale*terms.ss,scale*terms.ms,scale*terms.diffuse);
    }
}
