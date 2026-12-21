// Analytical checks derived from docs/pbr/rendering-model.md. All colors are linear.
#include "brdf.h"

#include <cmath>
#include <cstdio>
#include <algorithm>

namespace
{
	using namespace reference;

	int count = 0;
	int failures = 0;

	void check(const char* name, double value, double expected, double tolerance = 0, bool control = false)
	{
		const bool finite = std::isfinite(value) && std::isfinite(expected);
		const bool accepted = finite && std::abs(value-expected) <= tolerance;
		const bool pass = finite && accepted != control;
		failures += !pass;
		std::printf("%s{\"name\":\"%s\",\"observed\":", count++ ? ",\n" : "", name);
		if (std::isfinite(value))
			std::printf("%.17g", value);
		else
			std::printf("null");
		std::printf(",\"expected\":%.17g,\"absoluteTolerance\":%.17g,"
			"\"negativeControl\":%s,\"accepted\":%s,\"passed\":%s}",
			expected, tolerance, control ? "true":"false", accepted ? "true":"false", pass ? "true":"false");
	}

	constexpr Vec up{0,0,1};
	constexpr Vec oblique{0.8,0,0.6};
	constexpr Vec tilted{-0.8,0,0.6};
	constexpr Vec down{0,0,-1};
	constexpr Basis view{0.7,0.05}, light{0.6,0.1}, average{0.65,0.08};

	double card(double cosine)
	{
		return lambert(0.18, pi, cosine);
	}

	void incidence()
	{
		check("normal dielectric", fresnel(0.04,1), 0.04, 1e-6);
		check("negative kernel", kernel(1,1,-1,1,1).energy(), 0);
		check("tangent kernel", kernel(1,0,1,1,1).energy(), 0);
		check("grazing dielectric", fresnel(0.04,0), 1);
		check("half cosine dielectric", fresnel(0.04,0.5), 0.07, 1e-15);
		check("normal card", card(1), 0.18, 0.0018);
		check("single cosine", card(0.6), 0.108, 1e-15);
		check("sign-flipped incidence", card(-1), 0.18, 0.0018, true);
		check("negative light", card(-0.1), 0);
		check("horizon", card(0), 0);
		check("negative geometric incidence", geometry(up,oblique,up,{0.8,0,-0.6}).lit(), 0);
		check("negative shading incidence", geometry(up,tilted,up,oblique).lit(), 0);
		check("back view", geometry(up,up,down,up).lit(), 0);
		check("light tangent", geometry(up,up,up,{1,0,0}).lit(), 0);
		check("view tangent", geometry(up,up,{1,0,0},up).lit(), 0);
		check("degenerate sum", geometry(up,up,{1,0,1e-8},{-1,0,1e-8}).lit(), 0);
		check("zero normal", geometry(up,{0,0,0},up,up).lit(), 0);
		check("nonfinite direction", geometry(up,up,up,{NAN,0,0}).lit(), 0);
		check("inverted normal", geometry(up,down,up,up).lit(), 0);
		const auto g = geometry(up,tilted,oblique,up);
		check("geometric fallback", g.lit() && g.fallback, 1);
		check("fallback view", g.v, 0.6);
		check("fallback light", g.l, 1);
		const auto p = geometry(up,tilted,up,up);
		check("perturbed normal", p.lit() && !p.fallback, 1);
		check("perturbed incidence", p.l, 0.6);
		check("perturbed half cosine", p.h, 0.6);
		check("perturbed Fresnel cosine", p.t, 1);
	}

	void highlights()
	{
		check("floor at zero", alpha(0), 0.0036, 1e-16);
		check("below floor", alpha(0.059999), 0.0036, 1e-16);
		check("at floor", alpha(0.06), 0.0036, 1e-16);
		check("above floor", alpha(0.060001), 0.003600120001, 1e-16);
		check("squared mapping", alpha(0.5), 0.25);
		check("unit roughness", alpha(1), 1);
		check("peak", kernel(0.5,1,1,1,1).energy(), 4/pi, 1e-12);
		check("incorrect linear alpha peak", distribution(0.5,1)/4, 4/pi, 1e-12, true);
		check("floor peak", kernel(0,1,1,1,1).energy(), 1/(4*pi*0.00001296), 1e-9);
		check("correlated visibility", visibility(0.75,0.5,0.5), 4/std::sqrt(43.), 1e-14);
		check("GGX off normal", distribution(0.5,0.5), 64/(169*pi), 1e-14);

		// At unit roughness and normal view the azimuth drops out. Apply
		// fixed Simpson weights to l/(1+l) evaluated via the BRDF.
		double sum = 0;
		for (int i = 1; i <= 8; ++i)
		{
			const double l = i/8.;
			const double h = std::sqrt((1+l)/2);
			const double weight = i == 8 ? 1 : (i%2 ? 4 : 2);
			sum += weight * l * kernel(1,1,l,h,h).energy();
		}
		check("rough white single integral", 2*pi*sum/24, 1-std::log(2.), 0.0005);
	}

	void accounting()
	{
		const auto k = kernel(1,1,1,1,1);
		const auto d = evaluate(0.5,0,k,view,light,average,false);
		const auto c = evaluate(0.5,1,k,view,light,average,false);
		check("dielectric ss", d.ss, 0.01/pi, 1e-15);
		check("conductor ss", c.ss, 0.125/pi, 1e-15);
		check("single mode diffuse", d.diffuse, 0.5*0.922*0.876/(pi*0.894), 1e-15);
		check("single mode ms", d.ms+c.ms, 0);
		check("conductor diffuse", c.diffuse, 0);
		const double f = 3./35;
		const double gain = f*f*0.73/(1-f*0.27);
		const auto full = evaluate(0.5,0,k,view,light,average,true);
		check("two or more reflections", full.ms, gain*0.25*0.3/(pi*0.27), 1e-15);
		check("compensated diffuse", full.diffuse,
			0.5*(0.922-gain*0.25)*(0.876-gain*0.3)/(pi*(0.894-gain*0.27)), 1e-15);
		const auto metal = evaluate(0.5,1,k,view,light,average,true);
		const auto blend = evaluate(0.5,0.25,k,view,light,average,true);
		check("complete endpoint mix", blend.total(), 0.75*full.total()+0.25*metal.total(), 1e-15);
		check("unit conductor", reflectance(1,view,average,true), 1, 1e-15);
		check("colored conductor absorbs", reflectance(0.3,view,average,true) < 1, 1);
		check("dark base absorbs", reflectance(0.04,view,average,true) < 1, 1);
		const Basis perfect{0,1};
		const auto lossless = evaluate(1,0,k,perfect,perfect,perfect,true);
		check("lossless ms", lossless.ms, 0);
		check("no diffuse budget", lossless.diffuse, 0);
		const double delta = 0x1p-48;
		const Basis near{1-delta,0};
		check("near lossless ms", evaluate(1,1,k,near,near,near,true).ms, delta/pi, 1e-29);
		check("near lossless diffuse", evaluate(1,0,k,{delta,1-delta},{delta,1-delta},
			{delta,1-delta},true).diffuse, 0.96*delta/pi, 1e-29);
		check("excess energy", reflectance(1,{0.99,0.10},average,false), 0.501, 0.501, true);
	}

	void sweep()
	{
		double worst = 0, low = 0, high = 0, residual = 0, broken = 0;
		int samples = 0, invalid = 0;
		for (double z : {1.,0.6,0.1,0.01,1e-4,1e-6})
		{
			const Vec l{0,std::sqrt(1-z*z),z};
			const auto forward = geometry(up,up,oblique,l);
			const auto reverse = geometry(up,up,l,oblique);
			for (int ri = 0; ri <= 10; ++ri)
			for (int mi = 0; mi <= 10; ++mi)
			for (double color : {0.,0.18,0.7,1.})
			for (bool enabled : {false,true})
			{
				const double r = ri/10., m = mi/10.;
				auto sample = [&](Geometry g, Basis v, Basis incident)
				{
					return evaluate(color,m,kernel(r,g.v,g.l,g.h,g.t),v,incident,average,enabled);
				};
				const auto a = sample(forward,view,light);
				const auto b = sample(reverse,light,view);
				++samples;
				if (!forward.lit() || !reverse.lit() || !std::isfinite(a.total()) || !std::isfinite(b.total()))
					++invalid;
				low = std::min({low,a.ss,a.ms,a.diffuse,b.ss,b.ms,b.diffuse});
				// Check isolated lobes as well, including the zero-budget cases.
				auto compare = [&](double x, double y)
				{
					const double size = std::max(x,y);
					if (size <= 1e-10)
						residual = std::max(residual,std::abs(x-y));
					else
						worst = std::max(worst,std::abs(x-y)/size);
				};
				compare(a.ss,b.ss);
				compare(a.ms,b.ms);
				compare(a.diffuse,b.diffuse);
				const double scale = std::max(a.total(), b.total());
				if (scale > 1e-10)
				{
					worst = std::max(worst, std::abs(a.total()-b.total())/scale);
					broken = std::max(broken, std::abs(a.total()*z-b.total()*oblique.z)/scale);
				}
				else
					residual = std::max(residual,std::abs(a.total()-b.total()));

				// Symbolic hemispherical integrals with illustrative input
				// coefficients. Measured GGX rows are checked separately.
				const double d = reflectance(0.04,view,average,enabled);
				const double c = reflectance(color,view,average,enabled);
				const double rho = (1-m)*(d+color*(1-d))+m*c;
				if (!std::isfinite(rho) || rho < 0)
					++invalid;
				high = std::max(high,rho);
			}
		}
		check("samples", samples, 5808);
		check("invalid", invalid, 0);
		check("negative component minimum", low, 0);
		check("peak directional reflectance", high, 0.501, 0.501);
		check("reciprocity relative", worst, 0, 1e-4);
		check("near zero absolute residual", residual, 0, 1e-12);
		check("cosine inside BRDF", broken, 0, 1e-4, true);
	}
}

int main()
{
	std::printf("{\"revision\":1,\"model\":\"GGX correlated Smith Schlick\","
		"\"basis\":\"synthetic view [0.7,0.05], light [0.6,0.1], average [0.65,0.08]\","
		"\"roughWhite\":\"8 equal Simpson intervals in incoming cosine\",\"checks\":[\n");
	incidence();
	highlights();
	accounting();
	sweep();
	std::printf("],\"failures\":%d,\"passed\":%s}\n", failures, failures ? "false":"true");
	return failures ? 1 : 0;
}
