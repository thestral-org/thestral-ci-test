// Static client for the two synthetic peers on the private TAP segment.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <grp.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#define check(expr) do { if (!(expr)) { perror(#expr); exit(1); } } while (0)

static void drop_privileges(void) {
    int last;
    FILE *f = fopen("/proc/sys/kernel/cap_last_cap", "r");
    check(f && fscanf(f, "%d", &last) == 1 && last >= 0);
    fclose(f);
    for (int i = 0; i <= last; ++i)
        check(prctl(PR_CAPBSET_DROP, i, 0, 0, 0) == 0);
    check(setgroups(0, NULL) == 0);
    check(setresgid(65534, 65534, 65534) == 0);
    check(setresuid(65534, 65534, 65534) == 0);
    check(prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0);
}

static void guest_filter(void) {
    struct landlock_ruleset_attr rules = {
        .handled_access_net = LANDLOCK_ACCESS_NET_BIND_TCP | LANDLOCK_ACCESS_NET_CONNECT_TCP,
    };
    int fd = syscall(SYS_landlock_create_ruleset, &rules, sizeof rules, 0);
    check(fd >= 0);
    struct landlock_net_port_attr grant = {
        .allowed_access = LANDLOCK_ACCESS_NET_CONNECT_TCP, .port = 7001,
    };
    check(syscall(SYS_landlock_add_rule, fd, LANDLOCK_RULE_NET_PORT, &grant, 0) == 0);
    check(syscall(SYS_landlock_restrict_self, fd, 0) == 0);
    close(fd);

    // Limit this IPv4 client to TCP streams. No process on the host is filtered.
    struct sock_filter code[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_socket, 0, 7),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[0])),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AF_INET, 0, 4),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[1])),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SOCK_STREAM, 0, 2),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[2])),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, IPPROTO_TCP, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    struct sock_fprog filter = {.len = sizeof code / sizeof *code, .filter = code};
    check(prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &filter) == 0);
}

static struct sockaddr_in peer(const char *host, int port) {
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(port)};
    check(inet_pton(AF_INET, host, &addr.sin_addr) == 1);
    return addr;
}

static void tcp(const char *host, int port, int denial, char marker) {
    int fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    check(fd >= 0);
    struct sockaddr_in addr = peer(host, port);
    int result = connect(fd, (struct sockaddr *)&addr, sizeof addr);
    if (denial) {
        check(result < 0 && errno == denial);
    } else {
        char reply;
        check(result == 0 && write(fd, &marker, 1) == 1);
        check(read(fd, &reply, 1) == 1 && reply == 'K');
    }
    close(fd);
}

int main(int argc, char **argv) {
    check(argc == 2 && (!strcmp(argv[1], "on") || !strcmp(argv[1], "off")));
    int filtered = !strcmp(argv[1], "on");
    alarm(15);
    drop_privileges();
    if (filtered)
        guest_filter();
    tcp("192.0.2.1", 7001, 0, filtered ? '1' : '2');
    tcp("192.0.2.2", 7001, filtered ? ENETUNREACH : ECONNREFUSED, 0);
    // Management, signing, publication and one undeclared sibling.
    for (int port = 7002; port <= 7005; port++)
        tcp("192.0.2.1", port, filtered ? EACCES : ECONNREFUSED, 0);
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (filtered) {
        check(fd < 0 && errno == EPERM);
    } else {
        struct sockaddr_in addr = peer("192.0.2.1", 7001);
        char reply;
        check(fd >= 0 && connect(fd, (struct sockaddr *)&addr, sizeof addr) == 0);
        check(write(fd, "?", 1) == 1);
        check(read(fd, &reply, 1) < 0 && errno == ECONNREFUSED);
        close(fd);
    }
    return 0;
}
