// Directional single-scattering coefficients for the PBR material model.
// Original integration of the equations in docs/pbr/rendering-model.md.
#pragma once

#include <array>
#include <cmath>
#include <bit>
#include <numbers>
#include <span>
#include <thread>
#include <vector>

namespace pbr_bake
{
	constexpr unsigned size = 256;
	enum class Layout { Linear, Sqrt };

	struct Cell
	{
		double a, b, meanA, meanB;
	};

	using Row = std::array<Cell, size>;
	using Basis = std::array<Row, size>;

	struct Candidate
	{
		double height, cosine, jacobian;
	};

	// Hammersley v2, seed 0. Symmetry under
	// y -> -y lets us sample azimuth on [0,pi] with the base-2 radical inverse.
	inline std::vector<Candidate> sequence(unsigned count)
	{
		// Shift azimuth by half of the finest occupied dyadic bin.
		const double offset = std::numbers::pi * 0.5 / std::bit_ceil(count);
		std::vector<Candidate> points(count);
		for (unsigned i = 0; i < count; ++i)
		{
			double phi = offset;
			double step = std::numbers::pi;
			for (unsigned bits = i; bits; bits >>= 1)
			{
				step *= 0.5;
				phi += (bits & 1) * step;
			}
			// At normal view reflections leave the horizon at cap fraction
			// alpha^2/(1+alpha^2). Resolve this tail on smooth surfaces
			// with h=u^2. Midpoint weights 2u sum to count exactly in real arithmetic.
			const double u = (i + 0.5) / count;
			points[i] = { u*u, std::cos(phi), 2*u };
		}
		return points;
	}

	// Spherical cap change of variables from Dupuy & Benyoub (2023),
	// "Sampling Visible GGX Normals with Spherical Caps", arXiv:2306.05044.
	// Stretch V by (alpha,alpha,1) and normalize to U. On the unit sphere,
	// reflections with z > -U.z have an upper-hemisphere half vector.
	// Uniform area on this cap becomes projected visible area by the
	// reflection Jacobian 4(U.H). Stretch the half vector back for GGX.
	inline Cell integrate(double v, double alpha, std::span<const Candidate> points)
	{
		const double s = std::sqrt(1 - v*v);
		const double a2 = alpha*alpha;
		const double qv = std::sqrt(a2 + (1-a2)*v*v);
		const double ux = alpha*s / qv;
		const double uz = v / qv;
		double a = 0, b = 0;
		for (const Candidate& p : points)
		{
			const double hz = (1+uz)*p.height;
			const double z = hz-uz;
			const double radius2 = (1-z)*(1+z);
			const double x = std::sqrt(radius2)*p.cosine;
			const double hx = alpha*(ux+x);
			const double hy2 = a2*radius2*(1-p.cosine*p.cosine);
			const double norm2 = hx*hx + hy2 + hz*hz;
			const double dot = s*hx + v*hz;
			const double l = 2*hz*dot/norm2 - v;
			if (l <= 0)
			{
				continue;
			}

			// p_L = D / (2*(v+qv)). Dividing the cosine-weighted
			// response by p_L cancels D and gives weight 1 at v=0.
			const double ql = std::sqrt(a2 + (1-a2)*l*l);
			const double weight = p.jacobian*l*(v+qv) / (l*qv + v*ql);
			const double f = 1 - dot/std::sqrt(norm2);
			const double c = f*f*f*f*f;
			a += weight*(1-c);
			b += weight*c;
		}
		return { a/points.size(), b/points.size(), 0, 0 };
	}

	inline double view(unsigned column, Layout layout)
	{
		const double u = double(column)/(size-1);
		return layout == Layout::Sqrt ? u*u : u;
	}

	inline double roughness(unsigned row)
	{
		return 0.06 + 0.94*row/(size-1);
	}

	inline void integrateRow(Row& row, double r, Layout layout, std::span<const Candidate> points)
	{
		double meanA = 0, meanB = 0;
		row[0] = integrate(0, r*r, points);
		for (unsigned j = 1; j < size; ++j)
		{
			row[j] = integrate(view(j, layout), r*r, points);
			// Integrate the linear texture interpolant against 2v dv.
			// With x=sqrt(v) this is 4x^3 dx, so the product is at most
			// quartic. Three-point Gauss-Legendre is exact through degree 5.
			for (int k = -1; k <= 1; ++k)
			{
				const double t = (1 + k*std::sqrt(0.6))/2;
				const double x = (j-1+t)/(size-1);
				const double density = layout == Layout::Sqrt ? 4*x*x*x : 2*x;
				const double w = density*(k == 0 ? 8 : 5)/(18*(size-1));
				meanA += w*((1-t)*row[j-1].a + t*row[j].a);
				meanB += w*((1-t)*row[j-1].b + t*row[j].b);
			}
		}
		for (Cell& cell : row)
		{
			cell.meanA = meanA;
			cell.meanB = meanB;
		}
	}

	inline bool validSettings(unsigned count, Layout layout, unsigned workers)
	{
		return count >= 4096 && count <= 1048576 && workers >= 1 && workers <= size
			&& (layout == Layout::Linear || layout == Layout::Sqrt);
	}

	inline bool generate(Basis& table, unsigned count, Layout layout, unsigned workers)
	{
		if (!validSettings(count, layout, workers))
		{
			return false;
		}
		const auto points = sequence(count);
		auto bake = [&](unsigned start)
		{
			for (unsigned i = start; i < size; i += workers)
			{
				integrateRow(table[i], roughness(i), layout, points);
			}
		};
		std::vector<std::thread> threads;
		for (unsigned k = 1; k < workers; ++k)
		{
			threads.emplace_back(bake, k);
		}
		bake(0);
		for (auto& thread : threads)
		{
			thread.join();
		}
		return true;
	}
}
