// Staging storage for the fixed environment package. Supply trusted identities
// independently. Keep this object unchanged until replaceEnvironment returns.
#pragma once
#include <bgfx/pbr.h>
#include <CommonCrypto/CommonDigest.h>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

struct EnvironmentFiles
{
    bgfx::pbr::EnvironmentIdentity identity{};

    bool load(const char* directory, const char* key, const char* indexSha256)
    {
        ready = false;
        if (!directory || !decode(key,identity.key) || !decode(indexSha256,identity.indexSha256))
            return false;
        const int root = open(directory,O_RDONLY|O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW_ANY);
        if (root < 0)
            return false;
        const bool ok = readFile(root,"environment.bin",436,index)
            && readFile(root,"source.ktx",16777304,textures[0])
            && readFile(root,"diffuse.ktx",49220,textures[1])
            && readFile(root,"specular.ktx",4194140,textures[2])
            && readFile(root,"basis.ktx",1048644,textures[3])
            && readFile(root,"compact.ktx",262212,textures[4]);
        ready = close(root)==0 && ok;
        return ready;
    }

    bgfx::pbr::EnvironmentPackage package() const &
    {
        bgfx::pbr::EnvironmentPackage result{};
        if (ready)
        {
            result.index = {index.data(),uint32_t(index.size())};
            for (unsigned i=0; i<5; ++i)
                result.textures[i] = {textures[i].data(),uint32_t(textures[i].size())};
            result.sha256 = [](const void* data, uint32_t size, uint8_t* digest)
            {
                return data && digest && CC_SHA256(data,size,digest)==digest;
            };
        }
        return result;
    }
    bgfx::pbr::EnvironmentPackage package() const && = delete;

private:
    bool ready = false;
    std::vector<uint8_t> index, textures[5];

    static bool decode(const char* text, uint8_t* digest)
    {
        if (!text || std::strlen(text)!=64)
            return false;
        for (unsigned i=0; i<64; ++i)
        {
            const char c = text[i];
            const int v = c>='0' && c<='9' ? c-'0' : c>='A' && c<='F' ? c-'A'+10
                        : c>='a' && c<='f' ? c-'a'+10 : -1;
            if (v<0)
                return false;
            digest[i/2] = uint8_t(i%2 ? digest[i/2]+v : v*16);
        }
        return true;
    }

    static bool readFile(int root, const char* name, uint32_t size, std::vector<uint8_t>& bytes)
    {
        const int fd = openat(root,name,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
        if (fd<0)
            return false;
        struct stat st{};
        bool ok = fstat(fd,&st)==0 && S_ISREG(st.st_mode) && st.st_nlink==1 && st.st_size==size;
        if (ok)
        {
            bytes.resize(size+1);
            size_t pos = 0;
            while (pos<bytes.size())
            {
                const auto n = read(fd,bytes.data()+pos,bytes.size()-pos);
                if (n<0 && errno==EINTR)
                    continue;
                if (n<=0)
                {
                    ok = n==0;
                    break;
                }
                pos += size_t(n);
            }
            ok &= pos==size;
            bytes.resize(size);
        }
        return close(fd)==0 && ok;
    }
};
