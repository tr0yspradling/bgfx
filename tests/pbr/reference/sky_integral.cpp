// Integrate the continuous source for fixed local N,V pairs. Each row
// includes both refinements and a separate final-level seed.
#include "sky_single.h"
#include "sky_wide.h"

#include <atomic>
#include <charconv>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <thread>

namespace
{
    using namespace reference;

    struct Case
    {
        double r;
        Vec n, v;
    };

    struct Record
    {
        SkySingle single;
        SkyWide broad;
        Basis view, mean;
    };

    constexpr unsigned trials = 4;
    constexpr unsigned levels[] = {0,1,2,2};
    constexpr unsigned seeds[] = {719531,2599781,5061397,3227117};

    bool readCases(std::ifstream& in, std::vector<Case>& items)
    {
        for (std::string line; std::getline(in,line);)
        {
            std::istringstream row(line);
            unsigned id;
            Case q;
            if (!(row >> id >> q.r) || id != items.size() || id >= 16384 || !(q.r >= .06 && q.r <= 1))
                return false;
            for (auto d : {&q.n,&q.v})
            {
                if (!(row >> d->x >> d->y >> d->z))
                    return false;
                const double len = std::sqrt(dot(*d,*d));
                if (!(std::abs(len-1) < 1.e-9))
                    return false;
                *d = {d->x/len,d->y/len,d->z/len};
            }
            row >> std::ws;
            if (!row.eof() || !(dot(q.n,q.v)>0))
                return false;
            items.push_back(q);
        }
        return in.eof() && !items.empty();
    }

    void calculate(const Sky& sky, const std::vector<Case>& items, unsigned threads)
    {
        using Key = std::pair<double,unsigned>;
        const auto rules = [&] {
            std::map<Key,WideRule> table;
            for (auto& q : items)
                for (unsigned t=0; t<trials; ++t)
                    table.try_emplace(Key{q.r,t},q.r,levels[t],seeds[t]);
            return table;
        }();

        std::vector<std::array<Record,trials>> buffer(items.size());
        std::atomic_size_t next{0};
        std::atomic_size_t finished{0};
        auto run = [&] {
            for (;;)
            {
                const size_t i = next.fetch_add(1);
                if (i >= items.size())
                    break;
                const Case& q = items[i];
                const double mu = std::min(1.,dot(q.n,q.v));
                for (unsigned t=0; t<trials; ++t)
                {
                    const auto& rule = rules.at(Key{q.r,t});
                    Record& rec = buffer[i][t];
                    rec.single = integrateSingle(sky,q.n,q.v,q.r,levels[t],seeds[t]^0x9e3779b9u);
                    rec.broad = rule.integrate(sky,q.n);
                    rec.view = rule.view(mu);
                    rec.mean = rule.mean;
                }
                const size_t count = finished.fetch_add(1)+1;
                if (count%81 == 0 || count == items.size())
                    std::fprintf(stderr,"%zu/%zu complete\n",count,items.size());
            }
        };
        std::vector<std::thread> pool;
        for (unsigned i=1; i<threads; ++i)
            pool.emplace_back(run);
        run();
        for (auto& t : pool)
            t.join();

        std::cout << std::setprecision(17);
        for (size_t i=0; i<buffer.size(); ++i)
            for (unsigned t=0; t<trials; ++t)
            {
                const Record& rec = buffer[i][t];
                std::cout << i << ' ' << t << ' ' << (262144u<<levels[t]) << ' ' << seeds[t];
                for (auto rgb : {rec.single.a,rec.single.b,rec.broad.irradiance,rec.broad.diffuse,rec.broad.multiple})
                    for (double c : rgb)
                        std::cout << ' ' << c;
                for (auto b : {rec.view,rec.mean})
                    std::cout << ' ' << b.a << ' ' << b.b;
                std::cout << '\n';
            }
    }
}

int main(int argc, char** argv)
{
    if (argc != 4)
        return 1;
    unsigned threads;
    const auto* end = argv[3]+std::char_traits<char>::length(argv[3]);
    const auto parsed = std::from_chars(argv[3],end,threads);
    if (parsed.ptr != end || parsed.ec != std::errc() || !threads || threads>32)
        return 1;
    reference::Sky sky;
    std::vector<Case> items;
    std::ifstream in(argv[2]);
    if (!sky.load(argv[1]) || !readCases(in,items))
        return 1;
    calculate(sky,items,threads);
    return std::cout ? 0 : 2;
}
