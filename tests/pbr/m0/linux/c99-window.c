/* The stock 25-c99 main ignores command-line options. Observe only the X11
 * window identified by the launcher's unique argv[0], then request WM close. */
#define _POSIX_C_SOURCE 200809L
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static Window find_window(Display *dpy, Window parent, const char *title, int depth)
{
    Window root, ignored, *children = NULL, found = None;
    unsigned n = 0;
    if (!XQueryTree(dpy, parent, &root, &ignored, &children, &n))
        return None;
    for (unsigned i = 0; i < n && found == None; ++i) {
        XTextProperty name = {0};
        if (XGetWMName(dpy, children[i], &name) && name.value) {
            if (name.format == 8 && name.nitems == strlen(title)
                && !memcmp(name.value, title, name.nitems))
                found = children[i];
            XFree(name.value);
        }
        if (found == None && depth)
            found = find_window(dpy, children[i], title, depth - 1);
    }
    XFree(children);
    return found;
}

static int capture(Display *dpy, Window window, const char *file)
{
    XWindowAttributes a;
    if (!XGetWindowAttributes(dpy, window, &a) || a.map_state != IsViewable
        || a.width != 1280 || a.height != 720)
        return 0;
    XImage *image = XGetImage(dpy, window, 0, 0, a.width, a.height, AllPlanes, ZPixmap);
    if (!image)
        return 0;
    int result = 0;
    /* Wait for the rendered logo and debug text before recording the image. */
    int variation = 0;
    unsigned long background = XGetPixel(image, a.width - 1, a.height - 1);
    for (int y = 0; y < a.height; y += 4)
        for (int x = 0; x < a.width; x += 4)
            variation += XGetPixel(image, x, y) != background;
    if (variation > 100 && image->red_mask == 0xff0000
        && image->green_mask == 0xff00 && image->blue_mask == 0xff) {
        FILE *fp = fopen(file, "wbx");
        if (fp) {
            unsigned char header[18] = {0, 0, 2};
            header[12] = (unsigned char)a.width;
            header[13] = (unsigned char)(a.width >> 8);
            header[14] = (unsigned char)a.height;
            header[15] = (unsigned char)(a.height >> 8);
            header[16] = 24;
            header[17] = 32;
            fwrite(header, 1, sizeof header, fp);
            for (int y = 0; y < a.height; ++y)
                for (int x = 0; x < a.width; ++x) {
                    unsigned long color = XGetPixel(image, x, y);
                    fputc((int)(color & 255), fp);
                    fputc((int)((color >> 8) & 255), fp);
                    fputc((int)((color >> 16) & 255), fp);
                }
            result = !ferror(fp);
            if (fclose(fp) != 0)
                result = 0;
        }
    }
    XDestroyImage(image);
    return result;
}

int main(int argc, char **argv)
{
    if (argc != 3 || strncmp(argv[1], "m0-c99-", 7) != 0 || strlen(argv[1]) < 20)
        return 2;
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy)
        return 3;
    Window window = None;
    int saved = 0;
    for (int attempt = 0; attempt < 150 && !saved; ++attempt) {
        const struct timespec delay = {0, 100000000};
        nanosleep(&delay, NULL);
        if (!window)
            window = find_window(dpy, DefaultRootWindow(dpy), argv[1], 2);
        if (window)
            saved = capture(dpy, window, argv[2]);
    }
    if (window) {
        XEvent event = {0};
        event.xclient.type = ClientMessage;
        event.xclient.window = window;
        event.xclient.message_type = XInternAtom(dpy, "WM_PROTOCOLS", False);
        event.xclient.format = 32;
        event.xclient.data.l[0] = (long)XInternAtom(dpy, "WM_DELETE_WINDOW", False);
        event.xclient.data.l[1] = CurrentTime;
        XSendEvent(dpy, window, False, NoEventMask, &event);
        XSync(dpy, False);
    }
    printf("Matched own window %lu, captured %d, sent WM_DELETE_WINDOW %d\n",
           (unsigned long)window, saved, window != None);
    XCloseDisplay(dpy);
    return saved ? 0 : 1;
}
