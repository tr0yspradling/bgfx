// Native payload stage. The package publisher owns the staging directory.
#include "compact.h"
#include "diffuse.h"
#include "ktx.h"
#include "reflectance.h"
#include "separate.h"
#include "specular.h"
#include <cerrno>
#include <charconv>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <string_view>

namespace
{
    using namespace pbr_bake;
    namespace fs=std::filesystem;
    using Bytes=std::vector<uint8_t>;

    int fail(const std::string& reason)
    {
        std::fprintf(stderr,"pbr-bake: %s\n",reason.c_str());
        return 1;
    }

    bool decimal(const char* text,double& out)
    {
        // strtod also accepts whitespace, hex floats and named nonfinite values.
        const std::string_view token(text);
        if (token.empty() || token.find_first_not_of("0123456789+-.eE")!=token.npos)
            return false;
        char* end=nullptr;
        errno=0;
        out=std::strtod(text,&end);
        return errno==0 && *end=='\0' && std::isfinite(out);
    }

    bool workerCount(std::string_view text,unsigned limit,unsigned& workers)
    {
        const auto end=text.data()+text.size();
        const auto parsed=std::from_chars(text.data(),end,workers);
        return parsed.ec==std::errc{} && parsed.ptr==end && workers>0 && workers<=limit;
    }

    bool writeNew(const fs::path& path,const Bytes& data)
    {
        // Exclusive creation also handles late collisions and dangling links.
        auto file=std::fopen(path.string().c_str(),"wbx");
        if (!file)
            return false;
        const auto written=std::fwrite(data.data(),1,data.size(),file);
        return std::fclose(file)==0 && written==data.size();
    }

    int basis(const fs::path& path,const char* count)
    {
        unsigned workers;
        if (!workerCount(count,size,workers))
            return fail("basis requires 1 to 256 workers");
        std::error_code ec;
        if (path.extension()!=".ktx" || fs::symlink_status(path,ec).type()!=fs::file_type::not_found)
            return fail("expected a new .ktx output path");
        std::vector<float> values;
        Bytes bytes;
        std::string reason;
        if (!bakeReflectance(workers,values,reason) || !encodeTable(size,size,4,values,bytes,reason))
            return fail(reason);
        return writeNew(path,bytes) ? 0 : fail("cannot create basis payload");
    }

    int sky(char** args,bool compact)
    {
        const fs::path dir=args[3];
        std::error_code ec;
        if (!fs::is_directory(fs::symlink_status(dir,ec)) || !fs::is_empty(dir,ec) || ec)
            return fail("expected an existing empty sky output directory");
        if (!fs::is_regular_file(args[2],ec))
            return fail("expected a regular panorama file");
        double scale;
        unsigned workers;
        if (!decimal(args[5],scale) || scale<=0 || !workerCount(args[6],64,workers))
            return fail("sky requires positive scale and 1 to 64 workers");

        CompactLight light{};
        if (compact)
        {
            auto& axis=light.axis;
            auto& peak=light.peak;
            if (!decimal(args[7],axis.x) || !decimal(args[8],axis.y) || !decimal(args[9],axis.z)
                || !decimal(args[10],light.sharpness) || !decimal(args[11],peak.x)
                || !decimal(args[12],peak.y) || !decimal(args[13],peak.z) || !physical(peak))
                return fail("invalid compact light arguments");
            for (double* channel : {&peak.x,&peak.y,&peak.z})
            {
                const double scaled=*channel*scale;
                if (!(scaled<=65504) || (*channel>0 && float(scaled)==0))
                    return fail("scaled compact peak outside storage range");
                *channel=scaled;
            }
        }

        Panorama full,residual;
        std::string reason;
        if (!loadPanorama(args[2],args[4],scale,full,reason)
            || (compact && !separate(full,light,residual,reason)))
            return fail(reason);

        // The specular path evaluates the compact term separately. Diffuse
        // integrates the full panorama, resolving the narrow peak at 1024.
        Cube source,filtered;
        CubeLevel irradiance;
        Bytes sourceBytes,diffuseBytes,specularBytes,compactBytes;
        if (!buildCube(compact ? residual : full,512,source,reason)
            || !encodeCube(source.levels,sourceBytes,reason))
            return fail(reason);
        {
            Cube detailed;
            if ((compact && !buildCube(full,1024,detailed,reason))
                || !bakeDiffuse(compact ? detailed : source,workers,irradiance,reason)
                || !encodeCube({&irradiance,1},diffuseBytes,reason))
                return fail(reason);
        }
        std::vector<float> response(kCompactWidth*kCompactHeight,0);
        if ((compact && !bakeCompact(light.sharpness,response,reason))
            || !encodeTable(kCompactWidth,kCompactHeight,1,response,compactBytes,reason)
            || !bakeSpecular(source,1024,workers,filtered,reason,Sampling::EqualWork)
            || !encodeCube(filtered.levels,specularBytes,reason))
            return fail(reason);

        if (!writeNew(dir/"source.ktx",sourceBytes) || !writeNew(dir/"diffuse.ktx",diffuseBytes)
            || !writeNew(dir/"specular.ktx",specularBytes) || !writeNew(dir/"compact.ktx",compactBytes))
            return fail("cannot create sky payloads");
        std::printf("%u %u\n",full.width,full.height);
        return 0;
    }
}

int main(int argc,char** argv)
{
    if (argc==4 && std::string_view(argv[1])=="--basis")
        return basis(argv[2],argv[3]);
    if ((argc==7 || argc==14) && std::string_view(argv[1])=="--sky")
        return sky(argv,argc==14);
    return fail("expected --basis OUTPUT.ktx WORKERS or --sky INPUT OUTDIR linear-srgb SCALE WORKERS"
                " [AX AY AZ K RED GREEN BLUE]");
}
