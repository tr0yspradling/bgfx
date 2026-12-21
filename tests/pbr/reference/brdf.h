// Independent scalar CPU reference for docs/pbr/rendering-model.md.
// Inputs are validated unit directions and linear channel values. Basis rows
// come from the caller's independent quadrature, never from production data.
#pragma once

#include <algorithm>
#include <cmath>
#include <numbers>

namespace reference
{
	inline constexpr double pi = std::numbers::pi;

	struct Vec { double x, y, z; };

	inline double dot(Vec a, Vec b)
	{
		return a.x*b.x+a.y*b.y+a.z*b.z;
	}

	enum class Status { valid, invalidDirection, backFacing, degenerate };

	struct Geometry
	{
		double v = 0, l = 0, h = 0, t = 0;
		Status status = Status::invalidDirection;
		bool fallback = false;

		bool lit() const { return status == Status::valid; }
	};

	inline Geometry geometry(Vec ng, Vec n, Vec v, Vec l)
	{
		Geometry g;
		for (Vec x : {ng,n,v,l})
			if (!(std::abs(dot(x,x)-1) <= 1e-10))
				return g;
		if (dot(ng,n) < 0)
			return g;
		g.status = Status::backFacing;
		if (dot(ng,v) <= 0 || dot(ng,l) <= 0)
			return g;
		if (dot(n,v) <= 0)
		{
			n = ng;
			g.fallback = true;
		}
		if (dot(n,l) <= 0)
			return g;
		const Vec sum{v.x+l.x,v.y+l.y,v.z+l.z};
		const double length2 = dot(sum,sum);
		if (length2 < 1e-12)
		{
			g.status = Status::degenerate;
			return g;
		}
		const double length = std::sqrt(length2);
		g.v = std::min(dot(n,v),1.);
		g.l = std::min(dot(n,l),1.);
		g.h = std::min(dot(n,sum)/length,1.);
		g.t = std::min(length/2,1.); // |V+L|^2 = 2 V dot (V+L)
		g.status = Status::valid;
		return g;
	}

	inline double lambert(double albedo, double illuminance, double l)
	{
		return l <= 0 ? 0 : albedo*illuminance*l/pi;
	}

	inline double alpha(double roughness)
	{
		const double r = std::max(roughness,0.06);
		return r*r;
	}

	inline double distribution(double a, double h)
	{
		const double q = (1-h)*(1+h)+(a*h)*(a*h);
		return a*a/(pi*q*q);
	}

	inline double visibility(double a, double v, double l)
	{
		const auto q = [a](double x) { return std::sqrt(a*a+(1-a*a)*x*x); };
		return 0.5/(l*q(v)+v*q(l));
	}

	struct Basis
	{
		double a, b;
		double energy() const { return a+b; }
		double single(double f0) const { return f0*a+b; }
	};

	inline double fresnel(double f0, double t)
	{
		const double x = 1-t;
		return f0+(1-f0)*x*x*x*x*x;
	}

	// Unintegrated weights. Nonpositive directions contribute zero.
	inline Basis kernel(double roughness, double v, double l, double h, double t)
	{
		if (v <= 0 || l <= 0)
			return {};
		const double a = alpha(roughness);
		const double weight = distribution(a,h)*visibility(a,v,l);
		const double c = fresnel(0,t);
		return {weight*(1-c),weight*c};
	}

	inline double compensation(double f0, Basis average, bool enabled)
	{
		if (!enabled)
			return 0;
		const double f = f0+(1-f0)/21;
		return f*f*average.energy()/((1-f)+f*average.energy());
	}

	inline double reflectance(double f0, Basis view, Basis average, bool enabled)
	{
		return view.single(f0)+compensation(f0,average,enabled)*(1-view.energy());
	}

	struct Terms
	{
		double ss, ms, diffuse;
		double total() const { return ss+ms+diffuse; }
	};

	// Caller rejects unlit geometry before evaluating any of the lobes.
	inline Terms evaluate(double color, double metallic, Basis weights,
		Basis view, Basis light, Basis average, bool enabled)
	{
		const double kd = compensation(0.04,average,enabled);
		const double kc = compensation(color,average,enabled);
		const double missing = 1-average.energy();
		const double ms = missing == 0 ? 0 :
			(1-view.energy())*(1-light.energy())/(pi*missing);

		// Rewrite 1-R as (1-E)(1-K)+(1-F0)A to preserve small budgets.
		const auto budget = [kd](Basis b) { return (1-b.energy())*(1-kd)+0.96*b.a; };
		const double remaining = budget(average);
		const double diffuse = remaining == 0 ? 0 :
			color*budget(view)*budget(light)/(pi*remaining);
		return {
			(1-metallic)*weights.single(0.04)+metallic*weights.single(color),
			((1-metallic)*kd+metallic*kc)*ms,
			(1-metallic)*diffuse
		};
	}
}
