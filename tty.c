#include <termios.h>
#include <errno.h>

/* Inspect without changing modes: Vim may already own the raw terminal. */
int lolblood_tty_needs_raw(int fd)
{
    struct termios mode;
    int result;
    do {
        result = tcgetattr(fd, &mode);
    } while (result < 0 && errno == EINTR);
    if (result < 0) {
        return -1;
    }
    return (mode.c_lflag & (ICANON | ECHO)) != 0;
}
