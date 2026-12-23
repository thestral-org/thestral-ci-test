// The VM has its own kernel. Drop every capability and supplementary group
// before giving the fixture its private scratch directory and read-only input.
#define _GNU_SOURCE
#include <grp.h>
#include <linux/capability.h>
#include <sys/prctl.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2 || getuid() != 0)
        return 1;
    for (int i = 0; i <= CAP_LAST_CAP; i++)
        if (prctl(PR_CAPBSET_DROP, i, 0, 0, 0))
            return 2;
    if (setgroups(0, NULL) || setresgid(65534, 65534, 65534) ||
        setresuid(65534, 65534, 65534) || prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
        return 3;
    char *const env[] = {"HOME=/scratch/home", "TMPDIR=/scratch/tmp", "PATH=/bin", NULL};
    char *const args[] = {"/bin/sh", "-eu", argv[1], NULL};
    execve(args[0], args, env);
    return 4;
}
