// Standalone M2 directional table generator. Row zero is the smoothest.
#include "basis.h"

#include <algorithm>
#include <bit>
#include <charconv>
#include <chrono>
#include <cstdio>
#include <memory>
#include <string>
#include <string_view>

namespace
{
	using namespace pbr_bake;

	bool number(std::string_view text, unsigned& value)
	{
		const char* end = text.data() + text.size();
		auto result = std::from_chars(text.data(), end, value);
		return result.ec == std::errc{} && result.ptr == end;
	}

	struct Range
	{
		double lo = 1, hi = 0;
		bool add(double x)
		{
			lo = std::min(lo, x);
			hi = std::max(hi, x);
			return x >= 0 && x <= 1+1e-12;
		}

		void report(const char* name) const
		{
			std::printf(" min_%s=%.17g max_%s=%.17g", name, lo, name, hi);
		}
	};

	bool validate(const Basis& table, unsigned count)
	{
		Range a, b, ma, mb, energy, meanEnergy;
		const auto points = sequence(count);
		double grazing = 0;
		for (unsigned i = 0; i < size; ++i)
		{
			const Row& row = table[i];
			for (const Cell& c : row)
			{
				if (!a.add(c.a) || !b.add(c.b) || !ma.add(c.meanA) || !mb.add(c.meanB)
				||  !energy.add(c.a+c.b) || !meanEnergy.add(c.meanA+c.meanB)
				||  c.meanA+c.meanB >= 1)
				{
					return false;
				}
			}
			const double r = roughness(i);
			const Cell probe = integrate(1e-12, r*r, points);
			const double delta = std::abs(probe.a-row[0].a) + std::abs(probe.b-row[0].b);
			if (!(delta < 1e-6))
			{
				return false;
			}
			grazing = std::max(grazing, delta);
		}
		const Cell& rough = table.back().back();
		a.report("A");
		b.report("B");
		ma.report("mean_A");
		mb.report("mean_B");
		energy.report("E");
		meanEnergy.report("mean_E");
		std::printf(" rough_normal_E=%.17g grazing_delta=%.17g\n", rough.a+rough.b, grazing);
		return std::abs(rough.a+rough.b - (1-std::numbers::ln2)) <= 0.0005;
	}

	bool writeTable(const Basis& table, std::FILE* packed, std::FILE* raw)
	{
		static_assert(std::endian::native == std::endian::little);
		static_assert(sizeof(float) == 4 && sizeof(double) == 8);
		for (const Row& row : table)
		{
			float f32[size*4];
			double f64[size*4];
			unsigned i = 0;
			for (const Cell& c : row)
			{
				for (double value : {c.a, c.b, c.meanA, c.meanB})
				{
					f32[i] = static_cast<float>(value);
					f64[i++] = value;
				}
			}
			if (std::fwrite(f32, sizeof(f32), 1, packed) != 1
			||  std::fwrite(f64, sizeof(f64), 1, raw) != 1)
			{
				return false;
			}
		}
		return true;
	}
}

int main(int argc, char** argv)
{
	using namespace pbr_bake;
	unsigned count, workers;
	if (argc != 5 || !number(argv[2], count) || !number(argv[4], workers)
	|| (std::string_view(argv[3]) != "linear" && std::string_view(argv[3]) != "sqrt"))
	{
		std::fprintf(stderr, "usage: basis <output> <4096..1048576> <linear|sqrt> <1..256>\n");
		return 2;
	}
	const Layout layout = std::string_view(argv[3]) == "linear" ? Layout::Linear : Layout::Sqrt;
	if (!validSettings(count, layout, workers))
	{
		std::fprintf(stderr, "Expected 4096..1048576 samples and 1..256 workers\n");
		return 2;
	}
	const std::string sibling = std::string(argv[1]) + ".f64";
	std::FILE* packed = std::fopen(argv[1], "wbx");
	if (!packed)
	{
		std::perror(argv[1]);
		return 1;
	}
	std::FILE* raw = std::fopen(sibling.c_str(), "wbx");
	if (!raw)
	{
		std::perror(sibling.c_str());
		std::fclose(packed);
		std::remove(argv[1]);
		return 1;
	}
	auto table = std::make_unique<Basis>();
	const auto start = std::chrono::steady_clock::now();
	bool ok = generate(*table, count, layout, workers);
	const std::chrono::duration<double> elapsed = std::chrono::steady_clock::now() - start;
	std::printf("method=ggx-cap-hammersley-v2 seed=0 samples=%u workers=%u layout=%s seconds=%.6f",
		count, workers, argv[3], elapsed.count());
	ok = ok && validate(*table, count) && writeTable(*table, packed, raw);
	const int packedStatus = std::fclose(packed);
	const int rawStatus = std::fclose(raw);
	if (!ok || packedStatus || rawStatus)
	{
		std::fprintf(stderr, "Generation, validation or file write failed\n");
		std::remove(argv[1]);
		std::remove(sibling.c_str());
		return 1;
	}
	return 0;
}
