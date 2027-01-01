#include "portablegl.h"

int main()
{
    glContext context;
    pix_t* pixels = nullptr;

    if (!init_glContext(&context, &pixels, 2, 2)) {
        return 1;
    }
    set_glContext(&context);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    const pix_t black = pixels[0];

    glClearColor(1.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    const bool passed = glGetError() == GL_NO_ERROR && pixels[0] != black &&
                        pixels[0] == pixels[3];
    free_glContext(&context);
    return passed ? 0 : 1;
}
