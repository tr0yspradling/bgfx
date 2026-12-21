// Example 58. A perspective grid and an enlarged selection share a single
// HDR view with an ordinary Lambert card. Use run_grid.py to build or play.
#include "sample.h"

namespace
{
    using namespace sample;
    using Mode = pbr::LightingMode;
    constexpr uint32_t white = 0xf1f4f5, silver = 0xb0bbc3, accent = 0xffaa72, rule = 0x37434b;
    constexpr int modes[] = {0,2,3,4,5,6};

    struct Grid
    {
        pbr::Context* context = nullptr;
        bgfx::ProgramHandle surface = BGFX_INVALID_HANDLE, card = BGFX_INVALID_HANDLE;
        bgfx::UniformHandle cardLight = BGFX_INVALID_HANDLE;
        Mesh ball, detail, cylinder;
        Display display;
        pbr::MaterialRef materials[11][11]{}, strip;
        unsigned width = 0, height = 0;
        int row = 5, column = 4, choice = 0;
        double angle = 40;
        bool orbit = true, labels = true, frontal = false, redraw = true;
        unsigned draws = 0;

        ~Grid()
        {
            if (context && pbr::destroy(context) != Status::Ok)
                std::abort();
            for (auto h : {surface,card})
                if (bgfx::isValid(h)) bgfx::destroy(h);
            if (bgfx::isValid(cardLight)) bgfx::destroy(cardLight);
        }

        bool init(const MetalPrograms& pack)
        {
            if (pbr::create(context,bgfx::getCaps()) != Status::Ok
            ||  pbr::preflightLighting(*context) != Status::Ok)
                return false;
            surface = pack.create(@"surface");
            card = pack.create(@"card");
            cardLight = bgfx::createUniform("u_cardLight",bgfx::UniformType::Vec4);
            if (!bgfx::isValid(surface) || !bgfx::isValid(card) || !bgfx::isValid(cardLight)
            ||  !table(*context,surface) || !display.init(pack)
            ||  !ball.init(*context,shapes::sphere(96,48)) || !detail.init(*context,shapes::sphere(192,96))
            ||  !cylinder.init(*context,shapes::sweep(.260f,.042f,96)))
                return false;
            pbr::Material material{{.82f,.36f,.10f,1.f}};
            for (unsigned i = 0; i <= 10; ++i)
                for (unsigned j = 0; j <= 10; ++j)
                {
                    material.metallic = i*.1f;
                    material.roughness = j*.1f;
                    if (pbr::createMaterial(*context,material,materials[i][j]) != Status::Ok)
                        return false;
                }
            material.metallic = .5f;
            material.roughness = 1;
            return gradient(*context,material.metallicRoughnessMap)
                && pbr::createMaterial(*context,material,strip)==Status::Ok;
        }

        void key(unichar ch)
        {
            redraw = true;
            if (ch >= '1' && ch <= '6')
                choice = ch-'1';
            else switch (ch)
            {
            case NSLeftArrowFunctionKey:  column = std::max(0,column-1); break;
            case NSRightArrowFunctionKey: column = std::min(10,column+1); break;
            case NSDownArrowFunctionKey:  row = std::min(10,row+1); break;
            case NSUpArrowFunctionKey:    row = std::max(0,row-1); break;
            case ' ': orbit = !orbit; frontal = false; break;
            case '[': case ']':
                orbit = frontal = false;
                angle = std::fmod(angle + (ch=='[' ? 345 : 15),360.);
                break;
            case 'f': frontal = true; orbit = false; break;
            case 'h': labels = !labels; break;
            case 'r': column = 4; row = 5; choice = 0; orbit = labels = true; frontal = false; angle = 40; break;
            }
        }

        void tick(double dt)
        {
            if (orbit)
                angle = std::fmod(angle+dt*24,360.);
        }

        bool annotate()
        {
            TypeLayer layer(width,height);
            if (!layer.valid())
                return false;
            const auto bold = NSFontWeightSemibold;
            const auto medium = NSFontWeightMedium;
            NSArray* terms = @[@"Combined",@"Diffuse",@"Specular",@"Normals",@"Base color",@"Material inputs"];
            layer.disk(70,59,10,accent);
            layer.text(@"Direct lighting",96,33,40,white,bold);
            layer.text(@"Roughness  →        Metallic  ↓",461,46,21,silver,medium);
            layer.text(@"GGX    /    Single scattering",1219,47,20,silver,medium);
            layer.text(terms[choice],1857,40,28,accent,bold,2);
            layer.line(56,105,1864,105,1,rule);
            layer.line(1224,132,1224,1159,1,rule);
            layer.text(@"M / R",53,129,16,silver,bold);
            for (int i = 0; i <= 10; ++i)
            {
                NSString* value = [NSString stringWithFormat:@"%.1f",i*.1];
                layer.text(value,157+98*i,126,21,i==column?accent:silver,medium,1,true);
                layer.text(value,71,198+91*i,21,i==row?accent:silver,medium,1,true);
            }
            // Four small register marks leave every grid sphere visible.
            for (int dx : {-1,1})
                for (int dy : {-1,1})
                {
                    const float x = 157+98*column+43*dx;
                    const float y = 211+91*row+43*dy;
                    layer.line(x,y,x-14*dx,y,2.5,accent);
                    layer.line(x,y,x,y-14*dy,2.5,accent);
                }

            layer.text(@"Selected sphere",1290,146,29,white,bold);
            layer.text([NSString stringWithFormat:@"M  %.1f      R  %.1f",row*.1,column*.1],
                       1852,151,22,accent,medium,2,true);
            layer.text(@"Linear RGB",1290,693,20,silver,medium);
            layer.text(@"0.82     0.36     0.10",1852,693,20,white,medium,2,true);
            layer.line(1290,751,1852,751,1,rule);
            layer.text(@"Roughness sweep",1290,778,25,white,bold);
            layer.text(@"M  0.5",1852,781,20,silver,medium,2,true);
            layer.text(@"0.0",1311,944,18,silver,medium,0,true);
            layer.text(@"0.5",1575,944,18,silver,medium,1,true);
            layer.text(@"1.0",1839,944,18,silver,medium,2,true);
            layer.line(1290,991,1852,991,1,rule);
            layer.text(@"18% gray card",1474,1022,25,white,bold);
            layer.text(frontal ? @"Lambert   /   perpendicular" : @"Lambert   /   36° incidence",
                       1474,1061,20,silver,medium);
            layer.text(frontal ? @"0.180 linear   ·   π lx" : @"0.146 linear   ·   π lx",
                       1474,1094,19,accent,medium,0,true);
            layer.line(56,1193,1864,1193,1,rule);
            layer.text(@"1–6   View       ↑↓←→   Select       Space   Play / pause       [ ]   Step       F   Front       H   Labels       R   Reset",
                       57,1221,20,silver,medium);
            layer.disk(1655,1235,5,orbit ? 0x84dcbd : accent);
            layer.text(orbit ? @"Light rotating" : @"Light fixed",1674,1221,20,white,medium);
            return display.labels(layer.pixels());
        }

        bool grayCard(bgfx::Encoder& encoder, const pbr::Lighting& setup)
        {
            bgfx::VertexLayout layout;
            layout.begin().add(bgfx::Attrib::Position,3,bgfx::AttribType::Float)
                          .add(bgfx::Attrib::TexCoord0,2,bgfx::AttribType::Float).end();
            if (bgfx::getAvailTransientVertexBuffer(6,layout) < 6)
                return false;
            bgfx::TransientVertexBuffer buffer;
            bgfx::allocTransientVertexBuffer(&buffer,6,layout);
            float* vertex = reinterpret_cast<float*>(buffer.data);
            const float scale = std::min(width/1920.f,height/1280.f);
            for (unsigned i : {0,1,2,2,3,0})
            {
                *vertex++ = ((i==1 || i==2 ? 1437 : 1304)-960)*2*scale/width;
                *vertex++ = (640-(i<2 ? 1122 : 1024))*2*scale/height;
                *vertex++ = .5f;
                *vertex++ = .18f;
                *vertex++ = setup.toLight[2];
            }
            const float value[] = {sample::pi,sample::pi,sample::pi,0};
            encoder.setVertexBuffer(0,&buffer);
            encoder.setUniform(cardLight,value);
            encoder.setState(BGFX_STATE_WRITE_RGB | BGFX_STATE_WRITE_A | BGFX_STATE_WRITE_Z | BGFX_STATE_DEPTH_TEST_LESS);
            encoder.submit(1,card,0,BGFX_DISCARD_ALL);
            return true;
        }

        bool world(bgfx::Encoder& encoder, const pbr::Lighting& setup)
        {
            draws = 0;
            for (int i = 0; i <= 10; ++i)
                for (int j = 0; j <= 10; ++j)
                {
                    if (!ball.draw(*context,encoder,materials[i][j],(157+98*j-960)*.001f,
                                   (640-211-91*i)*.001f,-3.8f,.0405f))
                        return false;
                    ++draws;
                }
            if (!detail.draw(*context,encoder,materials[row][column],.610f,.205f,-3.8f,.221f)
            ||  !cylinder.draw(*context,encoder,strip,.610f,-.237f,-3.8f))
                return false;
            draws += 2;
            return grayCard(encoder,setup);
        }

        bool render(MetalHost& host, pbr::Extent size, NSString* name)
        {
            const unsigned ss = uint64_t(size.width)*size.height <= 3200000 ? 2 : 1;
            if (!display.resize(size.width,size.height,ss))
                return false;
            if (width != size.width || height != size.height)
            {
                width = size.width;
                height = size.height;
                redraw = true;
            }
            if (redraw && labels && !annotate())
                return false;
            redraw = false;
            pbr::Lighting light;
            const double polar = frontal ? 0 : 36*std::numbers::pi/180;
            const double azimuth = angle*std::numbers::pi/180;
            light.toLight[0] = float(-std::sin(polar)*std::cos(azimuth));
            light.toLight[1] = float(std::sin(polar)*std::sin(azimuth));
            light.toLight[2] = float(std::cos(polar));
            for (float& x : light.eye) x = 0;
            for (float& x : light.illuminance) x = sample::pi;
            light.mode = Mode(modes[choice]);
            constexpr bgfx::ViewId views[] = {1,2,3,4};
            const pbr::Extent raster{width*ss,height*ss};
            pbr::FrameTargets target;
            if (pbr::prepareFloatFrame(*context,{views,4,raster,raster},target) != Status::Ok)
                return false;
            camera(target,3800);
            bool ok = pbr::setLighting(*context,light)==Status::Ok;
            if (bgfx::Encoder* encoder = bgfx::begin())
            {
                ok = ok && world(*encoder,light);
                bgfx::end(encoder);
            }
            else
                ok = false;
            if (pbr::finishFrame(*context)!=Status::Ok || !ok
            ||  !display.draw(target.color,choice>=3,labels))
                return false;
            if (!name)
                return host.frame();

            Report snapshot = [@{@"mode":@(modes[choice]),@"row":@(row),@"column":@(column),
                @"lit_draws":@(draws),@"host_draws":@3,@"labels":@(labels),@"orbit":@(orbit),
                @"azimuth":@(angle),@"light":@[@(light.toLight[0]),@(light.toLight[1]),@(light.toLight[2])]}
                mutableCopy];
            return captureFrame(host,display,target,name,snapshot,light.mode==Mode::Normal);
        }

        bool replay(MetalHost& host)
        {
            // Invoke the same controls and recording path as the live sample.
            const pbr::Extent size = host.resize(2);
            if (size.width != 1920 || size.height != 1280)
                return false;
            host.report[@"shots"] = [NSMutableArray array];
            bgfx::setDebug(BGFX_DEBUG_PROFILER);
            const auto shot = [&](NSString* name)
            {
                @autoreleasepool { return render(host,size,name); }
            };
            key(' ');
            bool ok = shot(@"sphere-grid");
            key('2'); ok = ok && shot(@"grid-diffuse");
            key('3'); ok = ok && shot(@"grid-specular");
            key('4'); ok = ok && shot(@"grid-normals");
            key('5'); ok = ok && shot(@"grid-color");
            key('6'); ok = ok && shot(@"grid-inputs");
            key('1'); key('f'); ok = ok && shot(@"card-frontal");
            key('r'); tick(3.75);
            ok = ok && shot(@"grid-rotated");
            key('r'); key(' '); key('6'); key(NSRightArrowFunctionKey); key(NSDownArrowFunctionKey);
            ok = ok && shot(@"grid-selected");
            key('r'); key(' '); key('h');
            ok = ok && shot(@"grid-unlabelled");
            key('h'); key(']'); key('[');
            ok = ok && shot(@"grid-repeat");
            for (int i = 2; ok && i < 10; ++i)
                ok = shot([NSString stringWithFormat:@"grid-repeat-%d",i]);
            bgfx::setDebug(BGFX_DEBUG_NONE);
            return ok;
        }
    };
}

int main(int argc, const char** argv)
{
    @autoreleasepool
    {
        if (argc != 2)
            return 2;
        const bool demo = !std::strcmp(argv[1],"--demo");
        if (!demo && std::strcmp(argv[1],"--capture"))
            return 2;
        MetalHost host;
        MetalPrograms pack;
        bool ok = host.identify() && pack.load(host.report,@[@"surface",@"card",@"resolve",@"display"])
            && host.open(@"Direct lighting  ·  Material response",demo,NSMakeSize(960,640))
            && host.drain();
        if (ok)
        {
            if (!demo) [host.window orderBack:nil];
            NSArray* before = host.counts();
            {
                Grid grid;
                ok = grid.init(pack) && (demo ? sample::play(host,grid) : grid.replay(host));
            }
            ok &= host.drain();
            host.report[@"before"] = before;
            host.report[@"after"] = host.counts();
            ok &= [before isEqual:host.report[@"after"]];
        }
        return host.close(ok) ? 0 : 1;
    }
}
