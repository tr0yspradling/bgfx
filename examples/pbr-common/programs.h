// Include after metal_host.h. Validate the launcher's complete manifest and
// retain private copies of the verified stages before opening the window.
#pragma once
#include <CommonCrypto/CommonDigest.h>

struct MetalPrograms
{
    bool load(Report report, NSArray<NSString*>* names)
    {
        programs = nil;
        [report removeObjectForKey:@"programs_sha256"];
        [report removeObjectForKey:@"programs_loaded"];
        NSData* raw = [NSData dataWithContentsOfFile:@"metal/manifest.json"];
        const char* expected = std::getenv("PBR_PROGRAMS_SHA256");
        if (!expected || !raw || raw.length > UINT32_MAX || ![digest(raw) isEqual:@(expected)])
            return fail(@"manifest digest");
        NSDictionary* manifest = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
        NSDictionary* pins = @{
            @"bgfx": @"480b30456b652d39d5bff0e2cdba07755f3bb910",
            @"bx": @"dd48339d99bc5e5e54e16747779c909c8c95bb61",
            @"bimg": @"8ac8ecf85671fb4923bf8e4ca53c1af38563298a"
        };
        if (![manifest isKindOfClass:NSDictionary.class] || ![manifest[@"schema"] isEqual:@1]
            || ![manifest[@"renderer"] isEqual:@"Metal"] || ![manifest[@"profile"] isEqual:@"metal"]
            || ![manifest[@"format"] isEqual:@14] || ![manifest[@"platform"] isEqual:@"osx"]
            || ![manifest[@"pins"] isEqual:pins] || ![manifest[@"commit"] isEqual:report[@"commit"]]
            || ![manifest[@"build_id"] isEqual:report[@"build_id"]])
            return fail(@"manifest identity");

        NSDictionary* entries = manifest[@"entries"];
        if (![entries isKindOfClass:NSDictionary.class] || !names.count || entries.count != names.count
            || ![[NSSet setWithArray:entries.allKeys] isEqual:[NSSet setWithArray:names]])
            return fail(@"program list");
        NSMutableDictionary* loaded = [NSMutableDictionary dictionary];
        for (NSString* name in names)
        {
            NSDictionary* pair = entries[name];
            if (![pair isKindOfClass:NSDictionary.class] || pair.count != 2)
                return fail(name);
            NSDictionary* vs = pair[@"vertex"];
            NSDictionary* fs = pair[@"fragment"];
            NSData* vertex = read(name, @"vertex", vs);
            NSData* fragment = read(name, @"fragment", fs);
            if (!vertex || !fragment || ![vs[@"input_hash"] isEqual:@0]
                || [vs[@"output_hash"] isEqual:@0] || ![vs[@"output_hash"] isEqual:fs[@"input_hash"]]
                || ![vs[@"varying_sha256"] isEqual:fs[@"varying_sha256"]]
                || ![vs[@"layout"] isKindOfClass:NSDictionary.class]
                || ![vs[@"layout"] isEqual:fs[@"layout"]])
                return fail(name);
            loaded[name] = @[vertex, fragment];
        }
        programs = loaded;
        report[@"programs_loaded"] = [names sortedArrayUsingSelector:@selector(compare:)];
        report[@"programs_sha256"] = @(expected);
        return true;
    }

    bgfx::ProgramHandle create(NSString* name) const
    {
        NSArray<NSData*>* pair = programs[name];
        if (!pair)
            return BGFX_INVALID_HANDLE;
        auto vs = bgfx::createShader(bgfx::copy(pair[0].bytes, uint32_t(pair[0].length)));
        if (!bgfx::isValid(vs))
            return BGFX_INVALID_HANDLE;
        auto fs = bgfx::createShader(bgfx::copy(pair[1].bytes, uint32_t(pair[1].length)));
        bgfx::ProgramHandle result = BGFX_INVALID_HANDLE;
        if (bgfx::isValid(fs))
        {
            result = bgfx::createProgram(vs, fs, false);
            bgfx::destroy(fs);
        }
        bgfx::destroy(vs);
        return result;
    }

private:
    NSDictionary<NSString*, NSArray<NSData*>*>* programs = nil;

    static bool fail(NSString* detail)
    {
        std::fprintf(stderr, "Metal program preflight failed: %s\n", detail.UTF8String);
        return false;
    }

    static NSString* digest(NSData* data)
    {
        unsigned char bytes[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256(data.bytes, CC_LONG(data.length), bytes);
        NSMutableString* hex = [NSMutableString string];
        for (unsigned char byte : bytes)
            [hex appendFormat:@"%02x", byte];
        return hex;
    }

    // The pinned Metal writer emits sampler registers as zero. Inspect the
    // MSL entry arguments in addition to the v14 records to enforce slot order.
    static bool surfaceBindings(bool vertex, bool environment, bool punctual, NSDictionary* bindings, NSString* source)
    {
        NSMutableDictionary* required = [NSMutableDictionary dictionary];
        NSMutableString* block = [NSMutableString stringWithString:@"struct _Global\n{\n"];
        NSMutableString* signature = [NSMutableString stringWithFormat:
            @"\n%@ xlatMtlMain_out xlatMtlMain(xlatMtlMain_in in [[stage_in]], constant _Global& _mtl_u [[buffer(0)]]",
            vertex ? @"vertex" : @"fragment"];
        if (vertex)
        {
            required[@"u_modelViewProj"] = @[@4,@1,@0,@4,@0,@0,@0];
            required[@"u_model"] = @[@4,@1,@64,@4,@0,@0,@0];
            [block appendString:@"    float4x4 u_modelViewProj;\n    float4x4 u_model[1];\n"];
        }
        else
        {
            unsigned offset = 0;
            NSArray* vectors = @[@"u_pbrPaint", @"u_pbrMaterial", @"u_pbrEye", @"u_pbrLight", @"u_pbrLux", @"u_pbrSky"];
            if (environment)
            {
                required[@"u_view"] = @[@4,@1,@0,@4,@0,@0,@0];
                [block appendString:@"    float4x4 u_view;\n"];
                offset = 64;
                vectors = [vectors arrayByAddingObjectsFromArray:@[@"u_pbrRotation", @"u_pbrSun", @"u_pbrPeak"]];
            }
            for (NSString* key in vectors)
            {
                required[key] = @[@2,@1,@(offset),@1,@0,@0,@0];
                [block appendFormat:@"    float4 %@;\n", key];
                offset += 16;
            }
            if (punctual)
            {
                required[@"u_pbrLocal"] = @[@2,@24,@(offset),@24,@0,@0,@0];
                [block appendString:@"    float4 u_pbrLocal[24];\n"];
            }
            NSArray* textures = @[@"s_pbrBase", @"s_pbrData", @"s_pbrBasis"];
            NSArray* cubes = @[@"s_pbrSource", @"s_pbrIrradiance", @"s_pbrSpecular"];
            if (environment)
                textures = [[textures arrayByAddingObjectsFromArray:cubes] arrayByAddingObject:@"s_pbrCompact"];
            unsigned slot = 0;
            for (NSString* key in textures)
            {
                bool cube = [cubes containsObject:key];
                required[key] = @[@0,@0,@0,@0,@0,@(cube ? 4 : 2),@0];
                [signature appendFormat:@", texture%@<float> %@ [[texture(%u)]]", cube ? @"cube" : @"2d", key, slot++];
            }
            slot = 0;
            for (NSString* key in textures)
                [signature appendFormat:@", sampler %@Sampler [[sampler(%u)]]", key, slot++];
        }
        [block appendString:@"};"];
        [signature appendString:@")\n"];
        return [bindings isEqual:required] && [source containsString:block] && [source containsString:signature];
    }

    static bool checkBindings(NSString* name, bool vertex, NSData* data, NSDictionary* entry)
    {
        const auto* bytes = static_cast<const uint8_t*>(data.bytes);
        auto word = [bytes](size_t i) { return unsigned(bytes[i]) | (unsigned(bytes[i+1]) << 8); };
        unsigned fragment = vertex ? 0 : 0x10;
        NSMutableDictionary* bindings = [NSMutableDictionary dictionary];
        size_t i = 22;
        for (unsigned n = word(20); n; --n)
        {
            if (i >= data.length)
                return false;
            const unsigned length = bytes[i++];
            if (!length || i + length + 11 > data.length || std::memchr(bytes+i, 0, length))
                return false;
            NSString* key = [[NSString alloc] initWithBytes:bytes+i length:length encoding:NSASCIIStringEncoding];
            i += length;
            const unsigned type = bytes[i] ^ fragment;
            if (!key || (type & 0x10))
                return false;
            if ((type & 0xf) != 1) // Ignore only UniformType::End tags.
            {
                if (bindings[key])
                    return false;
                bindings[key] = @[@(type), @(word(i+1)), @(word(i+3)), @(word(i+5)),
                                  @(bytes[i+7]), @(bytes[i+8]), @(word(i+9))];
            }
            i += 11;
        }
        if (![bindings isEqual:entry[@"bindings"]] || i + 4 > data.length)
            return false;
        const size_t size = word(i) | (word(i+2) << 16);
        i += 4;
        const size_t end = i + size;
        if (end + 4 > data.length || bytes[end] || end + 4 + bytes[end+1]*2 != data.length
            || std::memchr(bytes+i, 0, size))
            return false;
        bool combined = [name isEqual:@"punctual-environment"];
        bool environment = combined || [name isEqual:@"environment"];
        bool punctual = combined || [name isEqual:@"punctual"];
        if (!environment && !punctual && ![@[@"surface", @"linear", @"swapped"] containsObject:name])
            return true;
        NSString* source = [[NSString alloc] initWithBytes:bytes+i length:size encoding:NSUTF8StringEncoding];
        return !(word(12) | word(14) | word(16) | word(18))
            && surfaceBindings(vertex, environment, punctual, bindings, source);
    }

    static NSData* read(NSString* name, NSString* stage, NSDictionary* entry)
    {
        NSString* file = [NSString stringWithFormat:@"%@.%@.bin", name, stage];
        if (![entry isKindOfClass:NSDictionary.class] || ![entry[@"stage"] isEqual:stage]
            || ![entry[@"file"] isEqual:file])
            return nil;
        NSData* data = [NSData dataWithContentsOfFile:[@"metal" stringByAppendingPathComponent:file]];
        if (data.length < 26 || data.length > UINT32_MAX || ![entry[@"bytes"] isEqual:@(data.length)]
            || ![entry[@"sha256"] isEqual:digest(data)])
            return nil;
        const auto* bytes = static_cast<const uint8_t*>(data.bytes);
        uint32_t hashes[2];
        std::memcpy(hashes, bytes + 4, sizeof(hashes));
        if (std::memcmp(bytes, [stage isEqual:@"vertex"] ? "VSH" : "FSH", 3) || bytes[3] != 14
            || !checkBindings(name, [stage isEqual:@"vertex"], data, entry)
            || ![entry[@"input_hash"] isEqual:@(hashes[0])] || ![entry[@"output_hash"] isEqual:@(hashes[1])])
            return nil;
        return data;
    }
};
