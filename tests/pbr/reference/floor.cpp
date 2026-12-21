// CPU-only sensitivity study. Input r is an effective floor, so the standard
// material clamp and the production lookup sampler must both stay out.
#include "quadrature.h"
#include <cstdio>

namespace
{
	using namespace reference;

	// With H proportional to (x,y,1), the projected GGX slope density is
	// a^2 / (pi*(a^2+x^2+y^2)^2). Reflection escapes for
	// (x - s/v)^2 + y^2 < 1/v^2, where V=(s,0,v). Integrate that disk in
	// strips. x=a*tan(t), y=a*sec(t)*tan(b) turns the density into
	// cos(t)*cos(b)^2/pi. Fold y by symmetry. The reflection Jacobian
	// contributes 4*(v+s*x), divided by 2*(l*qv+v*ql) for visibility.
	Basis strip(double r, double v, const Nodes& rule)
	{
		const double a = r*r;
		const double s = std::sqrt((1-v)*(1+v));
		const double lower = -v/(1+s), upper = (1+s)/v;
		const double start = std::atan(lower/a);
		const double span = std::atan(upper/a)-start;
		const double qv = std::sqrt(a*a+(1-a*a)*v*v);
		Basis result{};
		for (auto [u,wu] : rule)
		{
			const double t = start+span*u*u*(3-2*u);
			const double dt = span*6*u*(1-u)*wu;
			const double x = a*std::tan(t);
			const double scale = a/std::cos(t);
			const double projection = v+s*x;
			const double ymax = std::sqrt((upper-x)*(x-lower));
			const double extent = std::atan(ymax/scale);
			for (auto [w,ww] : rule)
			{
				const double b = extent*w*(2-w);
				const double db = 2*extent*(1-w)*ww;
				const double y = scale*std::tan(b);
				const double norm2 = 1+x*x+y*y;
				const double l = v*(ymax-y)*(ymax+y)/norm2;
				const double cosine = projection/std::sqrt(norm2);
				const double ql = std::sqrt(a*a+(1-a*a)*l*l);
				const double rho = std::cos(t)*std::cos(b)*std::cos(b)/pi;
				const double weight = 4*projection*rho*l*dt*db/(l*qv+v*ql);
				const double c = fresnel(0,cosine);
				result.a += (1-c)*weight;
				result.b += c*weight;
			}
		}
		return result;
	}
}

int main()
{
	std::puts("floor,n,view,A,B");
	for (double r : {0.04,0.06,0.08})
	{
		for (unsigned n : {128u,256u,512u})
		{
			const auto nodes = rule(n,913);
			const auto output = [=](double v, Basis b)
			{
				std::printf("%.2f,%u,%.9g,%.17g,%.17g\n",r,n,v,b.a,b.b);
			};
			for (double v : {1e-5,0.001,0.01,1.0})
				output(v,strip(r,v,nodes));
			Basis mean{};
			for (auto [u,w] : rule(n/2,327))
			{
				const Basis cell = strip(r,u*u,nodes);
				mean.a += 4*u*u*u*w*cell.a;
				mean.b += 4*u*u*u*w*cell.b;
			}
			output(-1,mean);
		}
	}
}
