#include <exception>
#include <cstdint>
#include <cstdio>
#include <dlfcn.h>
#include <sys/mman.h>
#include <unistd.h>

namespace {
using Address = std::uintptr_t;
constexpr int ForwardCount = 15;
constexpr int CallbackCount = 9;
void* forwardTargets[ForwardCount]{};
void* callbacks[CallbackCount]{};
bool (*setupThread)(void*) = nullptr;
void (*ensureTls)() = nullptr;
void (*cleanupThread)() = nullptr;

template<int Index, typename Result, typename... Args>
Result forward(Args... args)
{
    using Windows = Result (__attribute__((ms_abi)) *)(Args...);
    if (!setupThread(nullptr)) std::terminate();
    ensureTls();
    return reinterpret_cast<Windows>(forwardTargets[Index])(args...);
}

template<int Index, typename... Args>
__attribute__((ms_abi)) void dispatch(Args... args)
{
    using Managed = void (*)(Args...);
    reinterpret_cast<Managed>(callbacks[Index])(args...);
}

void* const forwardBridges[ForwardCount] = {
    reinterpret_cast<void*>(&forward<0, Address, int, std::uint64_t*, int>),
    reinterpret_cast<void*>(&forward<1, void, Address, Address>),
    reinterpret_cast<void*>(&forward<2, Address, Address, void*>),
    reinterpret_cast<void*>(&forward<3, void, Address>),
    reinterpret_cast<void*>(&forward<4, void, Address>),
    reinterpret_cast<void*>(&forward<5, void, Address>),
    reinterpret_cast<void*>(&forward<6, void, Address, void*, Address>),
    reinterpret_cast<void*>(&forward<7, void, Address, Address>),
    reinterpret_cast<void*>(&forward<8, void, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&forward<9, void, Address, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&forward<10, void, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&forward<11, void, Address, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&forward<12, void, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&forward<13, void, Address, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&forward<14, void, Address, Address, Address, Address, Address, Address, Address>),
};

void* const callbackBridges[CallbackCount] = {
    reinterpret_cast<void*>(&dispatch<0, Address, float>),
    reinterpret_cast<void*>(&dispatch<1, Address, float>),
    reinterpret_cast<void*>(&dispatch<2, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&dispatch<3, Address, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&dispatch<4, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&dispatch<5, Address, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&dispatch<6, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&dispatch<7, Address, Address, Address, Address, Address, Address, Address, Address>),
    reinterpret_cast<void*>(&dispatch<8, Address, Address, Address, Address, Address, Address, Address>),
};

Address imageBase = 0;
constexpr Address VerifiedImageSize = 0x9ef000;

bool region(Address start, std::size_t size, Address& page, std::size_t& length)
{
    if (!imageBase || !size || start < imageBase || size > VerifiedImageSize
        || start - imageBase > VerifiedImageSize - size) return false;
    auto pageSize = static_cast<Address>(sysconf(_SC_PAGESIZE));
    if (!pageSize || (pageSize & (pageSize - 1))) return false;
    page = start & ~(pageSize - 1);
    length = ((start + size + pageSize - 1) & ~(pageSize - 1)) - page;
    return length == pageSize; // Each verified Y51 patch fits wholly in one page.
}

int permissions(Address page)
{
    auto* maps = std::fopen("/proc/self/maps", "r");
    if (!maps) return -1;
    char line[512];
    int mode = -1;
    while (std::fgets(line, sizeof(line), maps)) {
        unsigned long first, last;
        char access[5];
        if (std::sscanf(line, "%lx-%lx %4s", &first, &last, access) != 3 || page < first || page >= last)
            continue;
        mode = (access[0] == 'r' ? PROT_READ : 0) | (access[1] == 'w' ? PROT_WRITE : 0)
            | (access[2] == 'x' ? PROT_EXEC : 0);
        break;
    }
    std::fclose(maps);
    return mode;
}
}

extern "C" Address y51_havok_linux_image(const char* wrapper)
{
    if (imageBase) return imageBase;
    auto* handle = dlopen(wrapper, RTLD_NOW | RTLD_NOLOAD);
    if (!handle) return 0;

    using GetExport = void* (*)(const char*, const char*);
    auto getExport = reinterpret_cast<GetExport>(dlsym(handle, "_Z10get_exportPKcS0_"));
    setupThread = reinterpret_cast<decltype(setupThread)>(dlsym(handle,
        "_Z19setup_nt_threadinfoPU6ms_abiF21EXCEPTION_DISPOSITIONP17_EXCEPTION_RECORDP16_EXCEPTION_FRAMEPPvPS3_E"));
    ensureTls = reinterpret_cast<decltype(ensureTls)>(dlsym(handle, "_Z31pe_ensure_tls_for_loaded_imagesv"));
    cleanupThread = reinterpret_cast<decltype(cleanupThread)>(dlsym(handle, "_Z25pe_cleanup_current_threadv"));
    if (getExport && setupThread && ensureTls && cleanupThread) {
        constexpr const char* dll = "VRage.Physics.Native.dll";
        auto collide = reinterpret_cast<Address>(getExport("?StepCollide@HkSession@@QEAAXM@Z", dll));
        auto solve = reinterpret_cast<Address>(getExport("?StepSolve@HkSession@@QEAAXM@Z", dll));
        if (collide > 0x0b1c70 && solve > 0x0b1d00 && collide - 0x0b1c70 == solve - 0x0b1d00)
            imageBase = collide - 0x0b1c70;
    }
    dlclose(handle);
    return imageBase;
}

extern "C" void* y51_havok_linux_forward(int index, void* target)
{
    auto address = reinterpret_cast<Address>(target);
    if (index < 0 || index >= ForwardCount || !imageBase || address < imageBase
        || address - imageBase >= VerifiedImageSize) return nullptr;
    forwardTargets[index] = target;
    return forwardBridges[index];
}

extern "C" void* y51_havok_linux_callback(int index, void* target)
{
    if (index < 0 || index >= CallbackCount || !target) return nullptr;
    callbacks[index] = target;
    return callbackBridges[index];
}

extern "C" int y51_havok_linux_allow_write(Address start, std::size_t size, int executable, int* previous)
{
    Address page;
    std::size_t length;
    if (!region(start, size, page, length)) return 0;
    int mode = permissions(page);
    if (mode < 0 || !(mode & PROT_READ) || (executable && !(mode & PROT_EXEC))) return 0;
    if (mprotect(reinterpret_cast<void*>(page), length, mode | PROT_WRITE) != 0) return 0;
    *previous = mode;
    return 1;
}

extern "C" void y51_havok_linux_restore(Address start, std::size_t size, int previous)
{
    Address page;
    std::size_t length;
    if (!region(start, size, page, length) || mprotect(reinterpret_cast<void*>(page), length, previous) != 0)
        std::terminate();
}

extern "C" void y51_havok_linux_cleanup_worker()
{
    if (cleanupThread) cleanupThread();
}
