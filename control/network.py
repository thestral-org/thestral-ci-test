"""One private Linux network namespace per guest. Its only devices are lo
and a TAP to QEMU. All listeners, packet counters and rules die with it.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import select
import socket
import subprocess
import sys


HOST = "192.0.2.1"
ALLOWED = (HOST, "tcp", 7001)
PROTECTED = [(HOST, "tcp", p) for p in (7002, 7003, 7004)]
SERVICES = [ALLOWED, *PROTECTED, (HOST, "tcp", 7005),
            ("192.0.2.2", "tcp", 7001), (HOST, "udp", 7001)]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def firewall(policy):
    def endpoints(key):
        return [(e["host"], e["protocol"], e["port"]) for e in policy[key]]

    grants = endpoints("network")
    protected = endpoints("protected_endpoints")
    require(protected == PROTECTED and grants == [ALLOWED, *protected],
            "fixture must request all three prohibited services")
    rules = ["*filter", ":INPUT DROP [0:0]", ":FORWARD DROP [0:0]",
             ":OUTPUT ACCEPT [0:0]", "-A INPUT -i lo -j ACCEPT"]
    for endpoint in SERVICES:
        host, proto, port = endpoint
        if endpoint in grants and endpoint not in protected:
            target = "ACCEPT"
        elif proto == "tcp":
            target = "REJECT --reject-with tcp-reset"
        else:
            target = "REJECT --reject-with icmp-port-unreachable"
        rules.append(f"-A INPUT -i cie0 -d {host} -p {proto} --dport {port} -j {target}")
    return "\n".join([*rules, "COMMIT", ""])


def listener(endpoint):
    host, proto, port = endpoint
    kind = socket.SOCK_STREAM if proto == "tcp" else socket.SOCK_DGRAM
    server = socket.socket(socket.AF_INET, kind)
    server.settimeout(3)
    server.bind((host, port))
    # An absent or misbound listener must never count as a denial.
    with socket.socket(socket.AF_INET, kind) as control:
        control.settimeout(3)
        if proto == "tcp":
            server.listen()
            control.connect((host, port))
            peer, address = server.accept()
            peer.close()
            require(address == control.getsockname(), "TCP preflight")
        else:
            control.sendto(b"control", (host, port))
            require(server.recv(64) == b"control", "UDP preflight")
    return server


def serve():
    require({name for _, name in socket.if_nameindex()} == {"lo", "cie0"},
            "listeners require a dedicated TAP namespace")
    servers = [listener(endpoint) for endpoint in SERVICES]
    print("ready", flush=True)
    expected = [b"1", b"2"]
    while True:
        ready, _, _ = select.select([*servers, sys.stdin], [], [], 240)
        require(ready, "timed out waiting for guest")
        for s in ready:
            if s is sys.stdin:
                require(sys.stdin.readline() == "verify\n" and not expected,
                        "guest did not complete both filter modes")
                return
            require(s is servers[0] and expected, "forbidden or extra service access")
            client, address = s.accept()
            with client:
                client.settimeout(3)
                require(address[0] == "192.0.2.10" and client.recv(1) == expected.pop(0),
                        "unexpected guest or filter order")
                client.sendall(b"K")


class Network:
    def __init__(self, name):
        self.prefix = ["sudo", "-n", "ip", "netns", "exec", name]

    def command(self, qemu):
        # Reap QEMU in the namespace before the controller's 180s watchdog.
        return self.unprivileged(["timeout", "-k", "5s", "160s", *qemu, "-netdev",
                                  "tap,id=lab,ifname=cie0,script=no,downscript=no",
                                  "-device", "virtio-net-pci,netdev=lab"])

    def unprivileged(self, argv):
        uid = os.getuid()
        require(uid != 0, "use a non-root QEMU caller")
        return [*self.prefix, "setpriv", "--reuid", str(uid), "--regid", str(os.getgid()),
                "--clear-groups", "--bounding-set=-all", "--no-new-privs",
                "env", "-i", "PATH=/usr/bin:/bin", *argv]

    def run(self, *args, data=None):
        return subprocess.run([*self.prefix, *args], input=data, text=True, check=True,
                              stdout=subprocess.PIPE, timeout=10).stdout

    def verify(self):
        self.server.communicate("verify\n", timeout=10)
        require(self.server.returncode == 0, "listener verification failed")
        # Every denied tuple must actually reach the external firewall in the
        # unfiltered run. A timeout, bad route or dead client cannot satisfy this.
        dump = self.run("iptables-save", "-c", "-t", "filter")
        hits = [int(line[1:].split(":", 1)[0]) for line in dump.splitlines()
                if " -A INPUT " in line and " -i cie0 " in line]
        require(len(hits) == len(SERVICES) and all(hits), f"missing TAP packets {hits}")
        return hits


@contextmanager
def fixture():
    policy = json.loads(Path(__file__).with_name("grants.json").read_text())
    rules = firewall(policy)
    name = "cie-" + secrets.token_hex(8)
    net = Network(name)
    ns = ["sudo", "-n", "ip", "netns"]
    subprocess.run([*ns, "add", name], check=True, timeout=10)
    try:
        net.run("ip", "link", "set", "lo", "up")
        net.run("ip", "tuntap", "add", "dev", "cie0", "mode", "tap", "user", str(os.getuid()))
        net.run("ip", "addr", "add", "192.0.2.1/24", "dev", "cie0")
        net.run("ip", "addr", "add", "192.0.2.2/32", "dev", "cie0")
        net.run("ip", "link", "set", "cie0", "up")
        net.run("iptables-restore", data=rules)
        argv = net.unprivileged(["/usr/bin/python3", "-I", "-B", __file__])
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as net.server:
            try:
                require(select.select([net.server.stdout], [], [], 10)[0]
                        and net.server.stdout.readline() == "ready\n", "listener startup")
                yield net
            finally:
                if net.server.poll() is None:
                    net.server.terminate()
                    net.server.wait(timeout=10)
    finally:
        subprocess.run([*ns, "delete", name], check=True, timeout=10)


if __name__ == "__main__":
    serve()
