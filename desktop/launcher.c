// Start the private Python runtime in-process so macOS grants access to Cadence.
#ifdef _WIN32
#include <windows.h>
#include <wchar.h>
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE prev, PWSTR args, int show) {
    static wchar_t exe[32768], path[32768];
    DWORD len = GetModuleFileNameW(NULL, exe, 32768);
    if (!len || len >= 32700) return 1;
    wcscpy(path, exe);
    wchar_t *name = wcsrchr(path, L'\\') + 1;
    wcscpy(name, L"python312.dll");
    HMODULE lib = LoadLibraryW(path);
    int (*run)(int, wchar_t **) = lib ? (void *)GetProcAddress(lib, "Py_Main") : NULL;
    wcscpy(name, L"app\\desktop\\app.py");
    wchar_t *argv[] = {exe, L"-I", L"-B", path, NULL};
    int result = run ? run(4, argv) : 1;
    if (result)
        MessageBoxW(NULL, L"Unable to start. Extract the entire Cadence folder and try again.",
                    L"Cadence", MB_ICONERROR);
    return result;
}
#else
#include <dlfcn.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    char exe[PATH_MAX], path[PATH_MAX];
    uint32_t n = sizeof(exe);
    if (_NSGetExecutablePath(exe, &n)) return 1;
    void *lib = dlopen("@executable_path/../lib/libpython3.12.dylib", RTLD_NOW | RTLD_GLOBAL);
    if (!lib) return 1;
    int (*run)(int, char **) = dlsym(lib, "Py_BytesMain");
    if (!run) return 1;
    int count = snprintf(path, sizeof(path), "%.*s/../Resources/app/desktop/app.py",
                         (int)(strrchr(exe, '/') - exe), exe);
    if (count < 0 || count >= sizeof(path)) return 1;
    char *argv[] = {exe, "-I", "-B", path, NULL};
    return run(4, argv);
}
#endif
