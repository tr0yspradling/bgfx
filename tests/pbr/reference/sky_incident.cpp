// Second ENV-03 method. Integrate directly over incoming polar angle and
// azimuth around N, independent of the primary changes of variable.
#include "sky.h"
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <vector>

namespace
{
    using reference::Vec;
    using reference::Sky;
    using reference::dot;
    using reference::pi;

    Vec perpendicular(Vec a, Vec b)
    {
        return {a.y*b.z-a.z*b.y, a.z*b.x-a.x*b.z, a.x*b.y-a.y*b.x};
    }

    bool normalize(Vec& d)
    {
        const double length = std::sqrt(dot(d,d));
        if (!(length > 0 && std::isfinite(length))) return false;
        d = {d.x/length,d.y/length,d.z/length};
        return true;
    }

    struct Node { double cosine, sine, weight; };

    // Preserve intervals around both peaks, then bisect the widest gaps
    // for the broad field. Wrap azimuth cuts to cover a source on the seam.
    struct Partition
    {
        std::vector<double> cuts;
        void focus(double center, double width, bool wrap)
        {
            auto add = [&](double x)
            {
                if (wrap) x = std::remainder(x,2*pi);
                if (x > cuts[0] && x < cuts[1]) cuts.push_back(x);
            };
            add(center);
            for (double d=std::max(width,1e-10); d<2*pi; d*=3)
            {
                add(center-d);
                add(center+d);
            }
        }

        std::vector<Node> nodes(size_t count) const
        {
            auto edges = cuts;
            std::sort(edges.begin(),edges.end());
            edges.erase(std::unique(edges.begin(),edges.end()),edges.end());
            if (edges.size()>1+count/8) return {};
            while (edges.size()<1+count/8)
            {
                size_t k=1;
                for (size_t i=2; i<edges.size(); ++i)
                    if (edges[i]-edges[i-1]>edges[k]-edges[k-1]) k=i;
                edges.insert(edges.begin()+k,(edges[k]+edges[k-1])/2);
            }

            // Positive roots of P8 and corresponding Gauss-Legendre weights.
            constexpr double root[] = {.1834346424956498,.5255324099163290,
                                       .7966664774136267,.9602898564975362};
            constexpr double weight[] = {.3626837833783620,.3137066458778873,
                                         .2223810344533745,.1012285362903763};
            std::vector<Node> out;
            for (size_t i=1; i<edges.size(); ++i)
            {
                const double mid=(edges[i]+edges[i-1])/2, half=(edges[i]-edges[i-1])/2;
                for (int j=0; j<4; ++j)
                    for (double x : {mid-half*root[j],mid+half*root[j]})
                        out.push_back({std::cos(x),std::sin(x),half*weight[j]});
            }
            return out;
        }
    };

    bool hemisphere(const Sky& sky, Vec n, Vec view, double v, double alpha,
                    int level, auto accumulate)
    {
        Vec y=perpendicular(view,n);
        if (dot(y,y)<1e-24)
            y=perpendicular(std::abs(n.x)<.7 ? Vec{1,0,0} : Vec{0,1,0},n);
        if (!normalize(y)) return false;
        const Vec x=perpendicular(y,n); // azimuth zero points toward the reflection
        Partition polar{{0,pi/2}}, azimuth{{-pi,pi}};
        polar.focus(std::acos(v),alpha,false);
        // At grazing incidence the reflection contracts across the view plane.
        azimuth.focus(0,alpha*v,true);
        if (sky.sharpness>0)
        {
            const double width=1/std::sqrt(sky.sharpness);
            polar.focus(std::acos(std::clamp(dot(n,sky.axis),-1.,1.)),width,false);
            azimuth.focus(std::atan2(dot(y,sky.axis),dot(x,sky.axis)),width,true);
        }

        const auto theta=polar.nodes(level==2 ? 1024 : 512);
        const auto phi=azimuth.nodes(level==0 ? 512 : 1024);
        if (theta.empty() || phi.empty()) return false;
        for (auto p : phi)
        {
            const Vec u{x.x*p.cosine+y.x*p.sine,x.y*p.cosine+y.y*p.sine,
                        x.z*p.cosine+y.z*p.sine};
            for (auto angle : theta)
            {
                const double l=angle.cosine, s=angle.sine;
                const Vec light{n.x*l+u.x*s,n.y*l+u.y*s,n.z*l+u.z*s};
                auto incident=sky.broad(light);
                const auto sun=sky.sun(light);
                for (int c=0; c<3; ++c) incident[c]+=sun[c];
                accumulate(light,l,l*s*angle.weight*p.weight/pi,incident);
            }
        }
        return true;
    }

    bool integrate(int id, const Sky& sky, double r, Vec n, Vec view)
    {
        if (!(r>=0 && r<=1) || !normalize(n) || !normalize(view)) return false;
        const double v=std::min(1.,dot(n,view));
        if (!(v>0)) return false;
        const double alpha=std::max(.06,r)*std::max(.06,r), a2=alpha*alpha;
        const auto q=[=](double c){ return std::sqrt(a2+(1-a2)*c*c); };
        const double qv=q(v);
        Vec reflection{2*v*n.x-view.x,2*v*n.y-view.y,2*v*n.z-view.z};
        if (!normalize(reflection)) return false;

        // The count is per integral. P has a different horizon, so sample
        // the entire hemisphere around R separately at the same resolution.
        for (int level=0; level<3; ++level)
        {
            double sum[12]{};
            auto scattering=[&](Vec light, double l, double projected, const reference::Rgb& incident)
            {
                const Vec h{view.x+light.x,view.y+light.y,view.z+light.z};
                const Vec tangent=perpendicular(n,h);
                const double len2=dot(h,h);
                const double d=a2+(1-a2)*dot(tangent,tangent)/len2;
                const double spec=projected*a2/(2*d*d*(v*q(l)+l*qv));
                const double f=std::max(0.,1-.5*std::sqrt(len2));
                const double b=spec*f*f*f*f*f;
                for (int c=0; c<3; ++c)
                {
                    sum[c]+=incident[c]*(spec-b);
                    sum[c+3]+=incident[c]*b;
                    sum[c+6]+=incident[c]*projected;
                }
            };
            if (!hemisphere(sky,n,view,v,alpha,level,scattering)) return false;

            // Virtual N=V=R makes p(L)=D(H)/4 and (N.H)^2=(1+l)/2.
            // The constant factor alpha^2/4 cancels when dividing by mass.
            double mass=0;
            auto filter=[&](Vec, double l, double projected, const reference::Rgb& incident)
            {
                const double d=a2+(1-a2)*(1-l)/2;
                const double weight=projected/(d*d);
                mass+=weight;
                for (int c=0; c<3; ++c) sum[c+9]+=incident[c]*weight;
            };
            if (!hemisphere(sky,reflection,reflection,1,alpha,level,filter) || !(mass>0)) return false;
            for (int c=0; c<3; ++c) sum[c+9]/=mass;
            for (double value : sum)
                if (!std::isfinite(value) || value<0) return false;
            std::cout<<id<<' '<<level<<' '<<(262144 << level);
            for (double value : sum) std::cout<<' '<<value;
            std::cout<<'\n';
        }
        return true;
    }
}

int main(int argc, char** argv)
{
    Sky sky;
    if (argc!=3 || !sky.load(argv[1])) return 1;
    std::ifstream input(argv[2]);
    std::cout<<std::setprecision(17);
    bool any=false;
    std::string line;
    while (std::getline(input,line))
    {
        std::istringstream row(line);
        int id;
        double r;
        Vec n, v;
        std::string tail;
        if (!(row>>id>>r>>n.x>>n.y>>n.z>>v.x>>v.y>>v.z) || row>>tail ||
            !integrate(id,sky,r,n,v)) return 1;
        any=true;
    }
    return any && input.eof() && std::cout ? 0 : 1;
}
