// FRAME-01. Load into owned memory before creating a window or initializing bgfx.
#include <CommonCrypto/CommonDigest.h>

struct ShaderPack
{
    NSData* vertex = nil;
    NSData* textured = nil;
    NSData* present = nil;
};

static NSString* digest(NSData* data)
{
    unsigned char bytes[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, CC_LONG(data.length), bytes);
    NSMutableString* hex = [NSMutableString string];
    for (unsigned char byte : bytes)
        [hex appendFormat:@"%02x", byte];
    return hex;
}

static NSString* loadPack(Report row, ShaderPack& pack)
{
    const auto start = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    row[@"cwd"] = NSFileManager.defaultManager.currentDirectoryPath;
    NSData* raw = [NSData dataWithContentsOfFile:@"manifest.json"];
    if (!raw || raw.length > UINT32_MAX)
        return @"manifest";
    NSDictionary* manifest = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
    if (![manifest isKindOfClass:NSDictionary.class] || ![manifest[@"schema"] isEqual:@1]
        || ![manifest[@"entries"] isKindOfClass:NSDictionary.class])
        return @"manifest";
    if (![manifest[@"renderer"] isEqual:@"Metal"] || ![manifest[@"profile"] isEqual:@"metal"]
        || ![manifest[@"platform"] isEqual:@"osx"] || ![manifest[@"format"] isEqual:@14])
        return @"profile";
    if (![manifest[@"build_id"] isEqual:row[@"build_id"]])
        return @"build";

    NSDictionary* entries = manifest[@"entries"];
    NSMutableDictionary* loaded = [NSMutableDictionary dictionary];
    uint32_t interface = 0;
    for (NSString* role in @[@"vertex", @"textured", @"present"])
    {
        NSDictionary* entry = entries[role];
        if (![entry isKindOfClass:NSDictionary.class])
            return [role stringByAppendingString:@".entry"];
        const bool vertex = [role isEqual:@"vertex"];
        NSString* variant = vertex ? @"clip-uv" : [role isEqual:@"present"] ? @"luminance-srgb" : @"linear-texture";
        if (![entry[@"stage"] isEqual:vertex ? @"vertex" : @"fragment"])
            return [role stringByAppendingString:@".stage"];
        if (![entry[@"variant"] isEqual:variant] || ![entry[@"defines"] isEqual:@[]])
            return [role stringByAppendingString:@".variant"];
        NSString* file = [role stringByAppendingString:@".bin"];
        if (![entry[@"file"] isEqual:file])
            return [role stringByAppendingString:@".file"];
        NSData* data = [NSData dataWithContentsOfFile:file];
        if (data.length < 26 || data.length > UINT32_MAX)
            return [role stringByAppendingString:@".payload"];
        const auto* bytes = static_cast<const uint8_t*>(data.bytes);
        if (std::memcmp(bytes, vertex ? "VSH" : "FSH", 3))
            return [role stringByAppendingString:@".stage"];
        if (bytes[3] != 14)
            return [role stringByAppendingString:@".format"];

        // v14 little-endian input and output hashes. The fragment output
        // encodes targets, so compare only each fragment input to the vertex.
        uint32_t hashes[2];
        std::memcpy(hashes, bytes + 4, sizeof(hashes));
        if (vertex)
            interface = hashes[1];
        if (!interface || hashes[0] != (vertex ? 0 : interface)
            || ![entry[@"input_hash"] isEqual:@(hashes[0])] || ![entry[@"output_hash"] isEqual:@(hashes[1])]
            || ![entry[@"varying_sha256"] isEqual:manifest[@"varying_sha256"]])
            return [role stringByAppendingString:@".varying"];
        loaded[role] = digest(data);
        if (![entry[@"sha256"] isEqual:loaded[role]] || ![entry[@"bytes"] isEqual:@(data.length)])
            return [role stringByAppendingString:@".digest"];
        if (vertex)
            pack.vertex = data;
        else if ([role isEqual:@"textured"])
            pack.textured = data;
        else
            pack.present = data;
    }

    // The launcher pins the complete manifest independently of these files.
    // Both fragments have the same header layout and could otherwise trade roles.
    const char* expected = std::getenv("M1_MANIFEST_SHA256");
    row[@"manifest_sha256"] = digest(raw);
    if (!expected || ![row[@"manifest_sha256"] isEqual:@(expected)] || entries.count != 3)
        return @"manifest.identity";
    row[@"loaded"] = loaded;
    row[@"load_ns"] = @(clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - start);
    return nil;
}
