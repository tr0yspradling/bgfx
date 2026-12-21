// Independent integration of the scalar model in brdf.h. The quadrature
// operates on the actual escaping domain and contains no production tables.
#pragma once

#include "brdf.h"
#include <random>
#include <utility>
#include <vector>

namespace reference
{
    using Nodes = std::vector<std::pair<double,double>>;

    // Integrate on [0,1] with a 16-point Gauss rule on each panel. Varying
    // the internal panel boundaries gives reproducible independent partitions.
    inline Nodes rule(unsigned count, unsigned seed)
    {
        constexpr int order = 16;
        const unsigned panels = count/order;
        if (!panels || count % order)
            return {};
        static const auto weights = []() {
            Nodes nodes;
            for (int i=0; i<order; ++i)
            {
                double x = -std::cos(pi*(i+0.75)/(order+0.5));
                double derivative = 0;
                for (int iteration=0; iteration<12; ++iteration)
                {
                    double p = 1, q = x;
                    for (int k=2; k<=order; ++k)
                    {
                        const double t = ((2*k-1)*x*q-(k-1)*p)/k;
                        p = q;
                        q = t;
                    }
                    derivative = order*(p-x*q)/(1-x*x);
                    const double correction = q/derivative;
                    x -= correction;
                    if (std::abs(correction) < 2e-16)
                        break;
                }
                nodes.emplace_back(x,2/((1-x*x)*derivative*derivative));
            }
            return nodes;
        }();
        Nodes result;
        result.reserve(count);
        std::minstd_rand generator(seed);
        double left = 0;
        for (unsigned i=1; i<=panels; ++i)
        {
            const double offset = (double(generator())/generator.max()-0.5)*0.4;
            const double right = i == panels ? 1. : (i+offset)/panels;
            for (auto [x,w] : weights)
                result.emplace_back((left+right+x*(right-left))/2,w*(right-left)/2);
            left = right;
        }
        return result;
    }

    struct Integral
    {
        Basis basis{};
        double lambert = 0, solidAngle = 0;
    };

    // V=(s,0,v). Write the half vector proportional to (p*cos(phi),p*sin(phi),1).
    // Reflection gives l=[v(1-p^2)+2sp*cos(phi)]/(1+p^2). The positive root of
    // this numerator bounds the radial integration. Set p = alpha*tan(beta).
    // D dOmega_H * 4(V.H) = 4/pi sin(beta) * (v cos(beta) + s alpha sin(beta)
    // * cos(phi)) dBeta dPhi. The mu=0 column is the positive limiting value.
    inline Integral slopes(double r, double v, const Nodes& azimuth, const Nodes& radius)
    {
        const double a = alpha(r), a2 = a*a;
        const double s = std::sqrt((1-v)*(1+v)), qv = std::sqrt(a2+(1-a2)*v*v);
        Integral result;
        for (auto [x,wx] : azimuth)
        {
            // Mirror symmetry supplies the other half. Cluster around the
            // transverse direction where the upper limit changes fastest.
            const double offset = 2*x-1;
            const double c = -s*std::sin((pi/2)*offset*offset*offset);
            const double dphi = 6*pi*offset*offset*wx;
            if (v == 0 && c <= 0)
                continue;
            const double d = std::hypot(v,c);
            const double end = v == 0 ? pi/2 : c > 0 ? std::atan2(c+d,a*v) : std::atan2(v,a*(d-c));
            for (auto [u,wu] : radius)
            {
                // Change variables with zero endpoint derivatives. The
                // grazing tail behind a narrow lobe needs the far endpoint.
                const double beta = end*u*u*u*(10+u*(-15+6*u));
                const double db = 30*end*u*u*(1-u)*(1-u)*wu;
                const double sn = std::sin(beta), cs = std::cos(beta);
                const double z = cs*cs+a2*sn*sn;
                const double projected = v*cs+c*a*sn;
                const double l = (v*(cs*cs-a2*sn*sn)+2*c*a*sn*cs)/z;
                if (l <= 0)
                    continue;
                const double factor = 4*sn*projected*dphi*db;
                const double angle = a2*factor/(z*z);
                result.solidAngle += angle;
                result.lambert += l*angle/pi;
                const double t = std::min(projected/std::sqrt(z),1.);
                const double weight = factor*l/(2*pi*(l*qv+v*std::sqrt(a2+(1-a2)*l*l)));
                const double k = fresnel(0,t);
                result.basis.a += weight*(1-k);
                result.basis.b += weight*k;
            }
        }
        return result;
    }

    inline Basis average(double r, const Nodes& views, const Nodes& azimuth, const Nodes& radius)
    {
        Basis total{};
        for (auto [v,w] : views)
        {
            const auto b = slopes(r,v,azimuth,radius).basis;
            total.a += 2*v*w*b.a;
            total.b += 2*v*w*b.b;
        }
        return total;
    }
}
