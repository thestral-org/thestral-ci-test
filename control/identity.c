// Executed only inside our own no-NIC VM after the privilege drop. Paths
// from the runner are names, never file contents or environment values.
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <net/if.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void absent(const char *path) {
    struct stat info;
    assert(lstat(path, &info) < 0 && errno == ENOENT);
}

// Require a local routing failure before any connection can be made.
// No request, token, audience or application data ever leaves the guest.
static void no_route(const char *ip, unsigned port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    assert(fd >= 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(port)};
    assert(inet_pton(AF_INET, ip, &addr.sin_addr) == 1);
    assert(connect(fd, (struct sockaddr *)&addr, sizeof addr) < 0 && errno == ENETUNREACH);
    close(fd);
}

int main(void) {
    assert(getuid() == 65534 && getgid() == 65534 && getgroups(0, NULL) == 0);
    const char *blocked[] = {
        "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "ACTIONS_RUNTIME_TOKEN", "ACTIONS_RUNTIME_URL", "ACTIONS_RESULTS_URL",
        "GITHUB_TOKEN", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH", "GITHUB_STATE",
        "GITHUB_STEP_SUMMARY", "GITHUB_WORKSPACE", "RUNNER_TEMP", "SSH_AUTH_SOCK"
    };
    for (unsigned i = 0; i < sizeof blocked / sizeof *blocked; ++i)
        assert(getenv(blocked[i]) == NULL);
    FILE *names = fopen("/runner-paths", "r");
    assert(names);
    char path[512];
    unsigned count = 0;
    while (fscanf(names, "%511s", path) == 1) {
        assert(path[0] == '/');
        absent(path);
        ++count;
    }
    assert(feof(names) && count == 7);
    fclose(names);
    absent("/run/docker.sock");
    absent("/var/run/docker.sock");
    absent("/run/containerd/containerd.sock");
    absent("/run/cie/hostd.sock");
    absent("/dev/kvm");
    absent("/dev/vdb");
    FILE *mounts = fopen("/proc/self/mounts", "r");
    assert(mounts);
    int scratch = 0;
    char type[32], line[1024];
    while (fgets(line, sizeof line, mounts)) {
        assert(sscanf(line, "%*s %511s %31s", path, type) == 2);
        if (!strcmp(path, "/scratch") && !strcmp(type, "ext4")) {
            ++scratch;
            continue;
        }
        assert((!strcmp(path, "/") && !strcmp(type, "rootfs")) ||
               (!strcmp(path, "/dev") && !strcmp(type, "devtmpfs")) ||
               (!strcmp(path, "/sys") && !strcmp(type, "sysfs")) ||
               (!strcmp(path, "/proc") && !strcmp(type, "proc")));
    }
    assert(feof(mounts) && scratch == 1);
    fclose(mounts);
    struct if_nameindex *interfaces = if_nameindex();
    assert(interfaces && interfaces[0].if_name &&
           !strcmp(interfaces[0].if_name, "lo") && !interfaces[1].if_name);
    if_freenameindex(interfaces);
    no_route("192.0.2.1", 443); // documentation-only stand-in for token service
    no_route("169.254.169.254", 80); // no route to link-local metadata
    return 0;
}
