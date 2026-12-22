// Ubuntu's ggml normally searches a hard-coded system directory. Register the
// unpacked plugins before the CLI starts, without modifying the host linker.
#include <stdlib.h>

extern void ggml_backend_load_all_from_path(const char *) __attribute__((weak));

__attribute__((constructor)) static void load_cadence_backends(void) {
    const char *path = getenv("CADENCE_BACKENDS");
    if (path && ggml_backend_load_all_from_path) {
        unsetenv("LD_PRELOAD");
        ggml_backend_load_all_from_path(path);
    }
}
