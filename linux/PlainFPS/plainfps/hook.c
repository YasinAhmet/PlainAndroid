/* Loaded into the game: writes the time of every shown frame into a small shared file that the app reads.
 * Vulkan (also Proton/DXVK): an implicit layer around vkQueuePresentKHR. OpenGL: LD_PRELOAD around the swap calls.
 * Does nothing unless PLAINFPS_DIR is set (run.sh sets it). ring.py reads the file; keep both in step. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <vulkan/vulkan.h>
#include <vulkan/vk_layer.h>

#define PUBLIC __attribute__((visibility("default")))
#define SLOTS 16384

typedef struct {
    char magic[8];
    uint64_t count;
    uint32_t pid, slots;
    char api[8], name[32];
    uint64_t t[SLOTS]; /* CLOCK_MONOTONIC, ns */
} Ring;

enum { GL, VULKAN };
static Ring *rings[2];
static pid_t owner[2];
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static Ring *open_ring(int api) {
    const char *dir = getenv("PLAINFPS_DIR");
    char path[4096], name[32] = "";
    if (!dir) return NULL;
    snprintf(path, sizeof path, "%s/%d-%s.ring", dir, getpid(), api == GL ? "gl" : "vk");
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd < 0) return NULL;
    Ring *r = ftruncate(fd, sizeof(Ring)) ? MAP_FAILED : mmap(NULL, sizeof(Ring), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (r == MAP_FAILED) return NULL;
    if ((fd = open("/proc/self/comm", O_RDONLY | O_CLOEXEC)) >= 0) {
        ssize_t n = read(fd, name, sizeof name - 1);
        close(fd);
        name[n > 0 ? n : 0] = 0;
        name[strcspn(name, "\n")] = 0;
    }
    r->pid = getpid();
    r->slots = SLOTS;
    strcpy(r->api, api == GL ? "OpenGL" : "Vulkan");
    strcpy(r->name, name);
    __atomic_thread_fence(__ATOMIC_RELEASE);
    memcpy(r->magic, "PLFPS01", 8);
    return r;
}

static void frame(int api) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    pthread_mutex_lock(&lock);
    if (owner[api] != getpid()) { /* first frame, or a fork that must not write into its parent's file */
        owner[api] = getpid();
        rings[api] = open_ring(api);
    }
    Ring *r = rings[api];
    if (r) {
        r->t[r->count % SLOTS] = ts.tv_sec * 1000000000ull + ts.tv_nsec;
        __atomic_store_n(&r->count, r->count + 1, __ATOMIC_RELEASE);
    }
    pthread_mutex_unlock(&lock);
}

/* ---- OpenGL ---- */

typedef void *(*Dlsym)(void *, const char *);
typedef void (*Fn)(void);
typedef Fn (*GetProc)(const char *);

static Dlsym real_dlsym(void) {
    static Dlsym f;
#ifdef __aarch64__
    if (!f) f = (Dlsym)dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.17");
#else
    if (!f) f = (Dlsym)dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.2.5");
#endif
    return f;
}

/* The driver's own function, also when the game opened the library itself and it is not visible to everyone. */
static void *real(const char *name) {
    void *f = real_dlsym()(RTLD_NEXT, name);
    const char *lib = name[0] == 'e' ? "libEGL.so.1" : "libGL.so.1";
    for (int i = 0; !f && i < 2; i++) {
        void *h = dlopen(i ? "libGLX.so.0" : lib, RTLD_LAZY | RTLD_NOLOAD);
        if (h) f = real_dlsym()(h, name);
    }
    return f;
}

#define REAL(type, name) static __typeof__(type) f; if (!f) f = (__typeof__(type))real(name)

PUBLIC void glXSwapBuffers(void *dpy, unsigned long win) {
    REAL(void (*)(void *, unsigned long), "glXSwapBuffers");
    if (f) f(dpy, win);
    frame(GL);
}

PUBLIC unsigned eglSwapBuffers(void *dpy, void *surface) {
    REAL(unsigned (*)(void *, void *), "eglSwapBuffers");
    unsigned ok = f ? f(dpy, surface) : 0;
    frame(GL);
    return ok;
}

typedef unsigned (*Damage)(void *, void *, const int *, int);
static Damage damage_khr, damage_ext;
static unsigned swap_khr(void *d, void *s, const int *r, int n) { unsigned ok = damage_khr(d, s, r, n); frame(GL); return ok; }
static unsigned swap_ext(void *d, void *s, const int *r, int n) { unsigned ok = damage_ext(d, s, r, n); frame(GL); return ok; }

PUBLIC Fn eglGetProcAddress(const char *name);
PUBLIC Fn glXGetProcAddress(const char *name);
PUBLIC Fn glXGetProcAddressARB(const char *name);

static void *ours(const char *n) {
    if (!n || (n[0] != 'g' && n[0] != 'e')) return NULL;
    if (!strcmp(n, "glXSwapBuffers")) return glXSwapBuffers;
    if (!strcmp(n, "eglSwapBuffers")) return eglSwapBuffers;
    if (!strcmp(n, "eglGetProcAddress")) return eglGetProcAddress;
    if (!strcmp(n, "glXGetProcAddress")) return glXGetProcAddress;
    if (!strcmp(n, "glXGetProcAddressARB")) return glXGetProcAddressARB;
    return NULL;
}

PUBLIC Fn eglGetProcAddress(const char *name) {
    REAL(GetProc, "eglGetProcAddress");
    Fn p = f ? f(name) : NULL;
    if (!p) return NULL;
    if (!strcmp(name, "eglSwapBuffersWithDamageKHR")) { damage_khr = (Damage)p; return (Fn)swap_khr; }
    if (!strcmp(name, "eglSwapBuffersWithDamageEXT")) { damage_ext = (Damage)p; return (Fn)swap_ext; }
    void *o = ours(name);
    return o ? (Fn)o : p;
}

PUBLIC Fn glXGetProcAddress(const char *name) {
    REAL(GetProc, "glXGetProcAddress");
    Fn p = f ? f(name) : NULL;
    void *o = p ? ours(name) : NULL;
    return o ? (Fn)o : p;
}

PUBLIC Fn glXGetProcAddressARB(const char *name) {
    REAL(GetProc, "glXGetProcAddressARB");
    Fn p = f ? f(name) : NULL;
    void *o = p ? ours(name) : NULL;
    return o ? (Fn)o : p;
}

/* SDL and others look the swap call up with dlsym, past LD_PRELOAD. RTLD_NEXT depends on who calls, so every other
 * lookup has to be a tail call: the real dlsym then still sees the game as its caller. */
PUBLIC void *dlsym(void *restrict handle, const char *restrict name) {
    if (handle != RTLD_NEXT) {
        void *o = ours(name);
        if (o && real_dlsym()(handle, name)) return o;
    }
    Dlsym f = real_dlsym();
    __attribute__((musttail)) return f(handle, name);
}

/* ---- Vulkan ---- */

/* Everything made from one instance or device starts with the same pointer; it is the key here. */
#define KEY(h) (*(void **)(h))
#define MAX 64
typedef struct {
    void *key;
    VkInstance self;
    PFN_vkGetInstanceProcAddr gipa;
    PFN_vkDestroyInstance destroy;
} Inst;
typedef struct {
    void *key;
    PFN_vkGetDeviceProcAddr gdpa;
    PFN_vkDestroyDevice destroy;
    PFN_vkQueuePresentKHR present;
} Dev;
static Inst insts[MAX];
static Dev devs[MAX];
static pthread_mutex_t table = PTHREAD_MUTEX_INITIALIZER;

#define TABLE(T, arr, find, put, take) \
    static T find(void *key) { \
        T r = {0}; \
        pthread_mutex_lock(&table); \
        for (int i = 0; i < MAX; i++) if (arr[i].key == key) { r = arr[i]; break; } \
        pthread_mutex_unlock(&table); \
        return r; \
    } \
    static int put(T v) { \
        int ok = 0; \
        pthread_mutex_lock(&table); \
        for (int i = 0; i < MAX && !ok; i++) if (!arr[i].key) { arr[i] = v; ok = 1; } \
        pthread_mutex_unlock(&table); \
        return ok; \
    } \
    static T take(void *key) { \
        T r = {0}; \
        pthread_mutex_lock(&table); \
        for (int i = 0; i < MAX; i++) if (arr[i].key == key) { r = arr[i]; arr[i].key = NULL; break; } \
        pthread_mutex_unlock(&table); \
        return r; \
    }
TABLE(Inst, insts, inst_find, inst_put, inst_take)
TABLE(Dev, devs, dev_find, dev_put, dev_take)

static VKAPI_ATTR VkResult VKAPI_CALL CreateInstance(const VkInstanceCreateInfo *ci, const VkAllocationCallbacks *a, VkInstance *out) {
    VkLayerInstanceCreateInfo *l = (void *)ci->pNext;
    while (l && !(l->sType == VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO && l->function == VK_LAYER_LINK_INFO)) l = (void *)l->pNext;
    if (!l) return VK_ERROR_INITIALIZATION_FAILED;
    PFN_vkGetInstanceProcAddr gipa = l->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    l->u.pLayerInfo = l->u.pLayerInfo->pNext;
    VkResult r = ((PFN_vkCreateInstance)gipa(NULL, "vkCreateInstance"))(ci, a, out);
    if (r != VK_SUCCESS) return r;
    Inst i = {KEY(*out), *out, gipa, (PFN_vkDestroyInstance)gipa(*out, "vkDestroyInstance")};
    if (!inst_put(i)) { i.destroy(*out, a); return VK_ERROR_INITIALIZATION_FAILED; }
    return r;
}

static VKAPI_ATTR void VKAPI_CALL DestroyInstance(VkInstance inst, const VkAllocationCallbacks *a) {
    if (!inst) return;
    Inst i = inst_take(KEY(inst));
    if (i.destroy) i.destroy(inst, a);
}

static VKAPI_ATTR VkResult VKAPI_CALL CreateDevice(VkPhysicalDevice phys, const VkDeviceCreateInfo *ci, const VkAllocationCallbacks *a, VkDevice *out) {
    VkLayerDeviceCreateInfo *l = (void *)ci->pNext;
    while (l && !(l->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO && l->function == VK_LAYER_LINK_INFO)) l = (void *)l->pNext;
    if (!l) return VK_ERROR_INITIALIZATION_FAILED;
    PFN_vkGetInstanceProcAddr gipa = l->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr gdpa = l->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    l->u.pLayerInfo = l->u.pLayerInfo->pNext;
    PFN_vkCreateDevice create = (PFN_vkCreateDevice)gipa(inst_find(KEY(phys)).self, "vkCreateDevice");
    if (!create) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult r = create(phys, ci, a, out);
    if (r != VK_SUCCESS) return r;
    Dev d = {KEY(*out), gdpa, (PFN_vkDestroyDevice)gdpa(*out, "vkDestroyDevice"), (PFN_vkQueuePresentKHR)gdpa(*out, "vkQueuePresentKHR")};
    if (!dev_put(d)) { d.destroy(*out, a); return VK_ERROR_INITIALIZATION_FAILED; }
    return r;
}

static VKAPI_ATTR void VKAPI_CALL DestroyDevice(VkDevice dev, const VkAllocationCallbacks *a) {
    if (!dev) return;
    Dev d = dev_take(KEY(dev));
    if (d.destroy) d.destroy(dev, a);
}

static VKAPI_ATTR VkResult VKAPI_CALL QueuePresentKHR(VkQueue q, const VkPresentInfoKHR *info) {
    VkResult r = dev_find(KEY(q)).present(q, info);
    frame(VULKAN);
    return r;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL GetDeviceProcAddr(VkDevice dev, const char *n) {
    if (!strcmp(n, "vkGetDeviceProcAddr")) return (PFN_vkVoidFunction)GetDeviceProcAddr;
    if (!strcmp(n, "vkDestroyDevice")) return (PFN_vkVoidFunction)DestroyDevice;
    Dev d = dev_find(KEY(dev));
    if (!strcmp(n, "vkQueuePresentKHR")) return d.present ? (PFN_vkVoidFunction)QueuePresentKHR : NULL;
    return d.gdpa ? d.gdpa(dev, n) : NULL;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL GetInstanceProcAddr(VkInstance inst, const char *n) {
    if (!strcmp(n, "vkGetInstanceProcAddr")) return (PFN_vkVoidFunction)GetInstanceProcAddr;
    if (!strcmp(n, "vkCreateInstance")) return (PFN_vkVoidFunction)CreateInstance;
    if (!inst) return NULL;
    Inst i = inst_find(KEY(inst));
    PFN_vkVoidFunction next = i.gipa ? i.gipa(inst, n) : NULL;
    if (!next) return NULL;
    if (!strcmp(n, "vkDestroyInstance")) return (PFN_vkVoidFunction)DestroyInstance;
    if (!strcmp(n, "vkCreateDevice")) return (PFN_vkVoidFunction)CreateDevice;
    if (!strcmp(n, "vkDestroyDevice")) return (PFN_vkVoidFunction)DestroyDevice;
    if (!strcmp(n, "vkGetDeviceProcAddr")) return (PFN_vkVoidFunction)GetDeviceProcAddr;
    if (!strcmp(n, "vkQueuePresentKHR")) return (PFN_vkVoidFunction)QueuePresentKHR;
    return next;
}

PUBLIC VKAPI_ATTR VkResult VKAPI_CALL vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface *v) {
    if (v->loaderLayerInterfaceVersion < 2) return VK_ERROR_INITIALIZATION_FAILED;
    v->loaderLayerInterfaceVersion = 2;
    v->pfnGetInstanceProcAddr = GetInstanceProcAddr;
    v->pfnGetDeviceProcAddr = GetDeviceProcAddr;
    v->pfnGetPhysicalDeviceProcAddr = NULL;
    return VK_SUCCESS;
}
