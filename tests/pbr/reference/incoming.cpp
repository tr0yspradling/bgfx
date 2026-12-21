// Secondary M2-T02 check in incoming zenith and azimuth. No lookup data.
#include "brdf.h"

#include <cmath>
#include <cstdio>

namespace
{
	using namespace reference;

	struct Integral
	{
		Basis weights{};
		double lambert = 0, missingCosine = 0;
		int evaluations = 0;
	};

	// Composite four-point Gauss-Legendre quadrature after
	// x = width*sinh(u). Uniform panels in u resolve x near zero and
	// still cover the entire tail. The nodes are the four roots of P4.
	template<class Sample>
	void interval(double extent, double width, int count, Sample sample)
	{
		if (extent == 0)
			return;
		const double half = 2*std::asinh(extent/width)/count;
		const double inner = std::sqrt((15-2*std::sqrt(30.))/35);
		const double outer = std::sqrt((15+2*std::sqrt(30.))/35);
		const double weight = (18+std::sqrt(30.))/36;
		for (int i = 0; i < count/4; ++i)
		for (double root : {-outer,-inner,inner,outer})
		{
			const double u = half*(2*i+1+root);
			const double w = std::abs(root) == inner ? weight : 1-weight;
			sample(width*std::sinh(u),half*w*width*std::cosh(u));
		}
	}

	Integral integrate(double r, double v, int polar, int azimuth)
	{
		Integral result;
		const double zenith = std::acos(v);
		const double tangent = std::sqrt((1-v)*(1+v));
		const double a = alpha(r);
		// The mirror direction has the viewer's zenith and opposite
		// horizontal component. Split the incoming zenith at this peak.
		for (int sign : {-1,1})
		{
			const double span = sign < 0 ? zenith : pi/2-zenith;
			// At grazing incidence Smith visibility also changes over O(v).
			interval(span,std::min(a,v),zenith == 0 ? polar : polar/2,[&](double offset, double dTheta)
			{
				const double theta = zenith+sign*offset;
				const double l = std::cos(theta);
				const double radial = std::sin(theta);
				// The sum direction has height v+l. A transverse
				// displacement of alpha*(v+l) spans the narrow GGX core.
				// Symmetry about the mirror plane supplies the other half.
				interval(pi,a*(v+l),azimuth,[&](double phi, double dPhi)
				{
					const double x = tangent-radial*std::cos(phi);
					const double y = radial*std::sin(phi);
					const double z = v+l;
					const double length = std::sqrt(x*x+y*y+z*z);
					const Basis k = kernel(r,v,l,std::min(1.,z/length),std::min(1.,length/2));
					const double solidAngle = 2*radial*dTheta*dPhi;
					const double projected = l*solidAngle;
					result.weights.a += projected*k.a;
					result.weights.b += projected*k.b;
					result.lambert += projected/pi;
					result.missingCosine += solidAngle/pi;
					++result.evaluations;
				});
			});
		}
		return result;
	}

	bool valid(const Integral& x)
	{
		return std::abs(x.lambert-1) < 1e-10
			&& std::abs(x.missingCosine-1) > 0.5
			&& std::abs(x.missingCosine-2) < 1e-10
			&& x.weights.a >= 0 && x.weights.b >= 0
			&& x.weights.energy() > 0 && x.weights.energy() <= 1+1e-8;
	}

	bool controls()
	{
		const Integral x = integrate(1,1,512,512);
		const bool ok = valid(x) && std::abs(x.weights.energy()-(1-std::log(2.))) < 1e-10;
		std::fprintf(stderr,"Lambert=%.17g missing_cosine=%.17g rough_white=%.17g controls=%s\n",
			x.lambert,x.missingCosine,x.weights.energy(),ok ? "pass" : "fail");
		return ok;
	}

	bool solve(double r, double v)
	{
		constexpr double tolerance = 1e-7;
		Basis previous{};
		int evaluations = 0;
		int consecutive = 0;
		for (int i = 0; i <= 6; ++i)
		{
			const Integral x = integrate(r,v,512 << ((i+1)/2),512 << (i/2));
			evaluations += x.evaluations;
			const double change = std::max(std::abs(x.weights.a-previous.a),std::abs(x.weights.b-previous.b));
			std::fprintf(stderr,"r=%.17g v=%.17g n=%d A=%.17g B=%.17g change=%.9g tolerance=%.9g\n",
				r,v,x.evaluations,x.weights.a,x.weights.b,change,tolerance);
			if (!valid(x))
				return false;
			consecutive = i && change < tolerance ? consecutive+1 : 0;
			if (consecutive == 2)
			{
				std::printf("%.17g %.17g %d\n",x.weights.a,x.weights.b,evaluations);
				return true;
			}
			previous = x.weights;
		}
		return false;
	}
}

int main()
{
	if (!controls())
		return 1;
	double r, v;
	int fields;
	while ((fields = std::scanf("%lf%lf",&r,&v)) == 2)
		if (!(r >= 0 && r <= 1 && v > 0 && v <= 1) || !solve(r,v))
			return 1;
	return fields == EOF && !std::ferror(stdin) ? 0 : 1;
}
