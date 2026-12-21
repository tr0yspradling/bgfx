// Dielectric single-scatter integrals for the independent grid comparison.
// Each row exports two refinement changes, a midpoint interpolation check,
// cosine average and 1025 directional coefficients at v=(k/1024)^2.
#include "quadrature.h"
#include <array>
#include <cstdio>
#include <thread>

namespace
{
    using namespace reference;
    constexpr unsigned intervals = 1024;
    using Row = std::array<double,intervals+5>;

    void generate(double r, Row& row)
    {
        std::array<double,intervals*2+1> samples{};
        for (unsigned order : {128,256,512})
        {
            const auto a = rule(order,701), b = rule(order,702);
            auto views = rule(order/2,703);
            for (auto& [x,w] : views)
            {
                w *= 2*x;
                x *= x;
            }
            const double mean = average(r,views,a,b).single(.04);
            double change = std::abs(mean-row[3]);
            row[3] = mean;
            // Reintegration at 33 fixed positions includes both endpoints
            // and the transverse region close to the horizon.
            for (unsigned k=0; k<samples.size(); k+=order==128 ? 1 : 64)
            {
                const double x = double(k)/(2*intervals);
                const double value = slopes(r,x*x,a,b).basis.single(.04);
                change = std::max(change,std::abs(value-samples[k]));
                samples[k] = value;
            }
            if (order == 128)
            {
                for (unsigned i=0; i<=intervals; ++i)
                    row[4+i] = samples[2*i];
                for (unsigned i=1; i<samples.size(); i+=2)
                    row[2] = std::max(row[2],std::abs(samples[i]-(samples[i-1]+samples[i+1])/2));
            }
            else
                row[order==256 ? 0 : 1] = change;
        }
    }
}

int main()
{
    std::array<Row,11> rows{};
    std::array<std::thread,11> threads;
    for (unsigned i=0; i<rows.size(); ++i)
        threads[i] = std::thread(generate,i/10.,std::ref(rows[i]));
    for (auto& thread : threads)
        thread.join();
    for (const auto& row : rows)
    {
        for (double x : row)
        {
            if (!std::isfinite(x) || x<0 || x>1)
                return 1;
            std::printf("%.17g ",x);
        }
        std::puts("");
    }
}
