#include "compact.h"
#include <cmath>
#include <numbers>
#include <utility>

namespace pbr_bake
{
    namespace
    {
        // The integral of D(H) max(0,R.L)/4 on the incident sphere.
        double mass(double q)
        {
            const double a=1+q,b=1-q,t=b/a;
            if (t>=.02)
                return 2*q/(b*b)*(b/(2*q)+std::log1p(-t));
            // At roughness one the first form loses precision. Integrate
            // x/(1-t*x)^2 on [0,1] using its absolutely convergent series.
            double sum=0;
            for (int n=8;n>=0;--n)
                sum=(n+1.)/(n+2.)+t*sum;
            return 2*q/(a*a)*sum;
        }

        // A ring about the light axis has R.L = c+d*cos(phi). Averaging
        // R.L / (a-b*cos(phi))² follows by differentiating the mean of
        // 1/(a-b*cos(phi)), which is 1/sqrt(a²-b²) on a full ring.
        double ring(double c,double d,double q)
        {
            if (c<=-d)
                return 0;
            const double a=1+q-(1-q)*c,b=(1-q)*d;
            if (c>=d)
            {
                const double den=(a-b)*(a+b);
                return (c*a+d*b)/(den*std::sqrt(den));
            }
            // Only rings cut by the horizon need explicit azimuths.
            // Integrate the visible arc, symmetric about phi=0.
            constexpr unsigned steps=32;
            const double half=std::acos(-c/d);
            double sum=0;
            for (unsigned i=0;i<steps;++i)
            {
                const double x=std::cos(half*(i+.5)/steps),w=a-b*x;
                sum+=(c+d*x)/(w*w);
            }
            return sum*half/(steps*std::numbers::pi);
        }
    }

    bool bakeCompact(double k,std::vector<float>& out,std::string& reason)
    {
        if (!(k>=4096 && k<=65536))
        {
            reason="compact source sharpness outside [4096,65536]";
            return false;
        }
        // Let s = sqrt(2*k*(1-cos(gamma))) about the light axis. Then a
        // ring contributes exp(-s²/2) * (2*pi*s/k) ds. Omitted probability
        // above nine standard deviations is exp(-40.5). Simpson weights
        // include the factor two from the azimuth times D(H)/4.
        constexpr unsigned intervals=192;
        constexpr double h=9./intervals;
        struct Knot { double cosine,sine,weight; };
        Knot rings[intervals+1];
        for (unsigned i=0;i<=intervals;++i)
        {
            const double s=h*i,t=s*s/(2*k);
            const int m=(i==0 || i==intervals) ? 1 : (i%2 ? 4 : 2);
            rings[i]={1-t,std::sqrt(t*(2-t)),m*(2*h/(3*k))*s*std::exp(-s*s/2)};
        }
        std::vector<float> response(kCompactWidth*kCompactHeight);
        for (unsigned y=0;y<kCompactHeight;++y)
        {
            const double r=.06*std::pow(1/.06,double(y)/(kCompactHeight-1));
            const double q=r*r*r*r,norm=q/mass(q);
            for (unsigned x=0;x<kCompactWidth;++x)
            {
                const double u=double(x)/(kCompactWidth-1),t=2*u*u*u*u;
                const double cb=1-t,sb=std::sqrt(t*(2-t));
                double sum=0;
                for (const auto& row:rings)
                    sum+=row.weight*ring(cb*row.cosine,sb*row.sine,q);
                if (!(sum*norm>=0 && sum*norm<=1))
                {
                    reason="invalid compact source response";
                    return false;
                }
                response[y*kCompactWidth+x]=float(sum*norm);
            }
        }
        out=std::move(response);
        reason.clear();
        return true;
    }
}
