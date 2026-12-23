"""Trusted Actions controller. The serial console is never an Actions command channel."""
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import uuid


def run(*args, **opts):
    return subprocess.run(args, check=True, timeout=90, stdout=subprocess.PIPE, **opts).stdout


def unpack(revision, path):
    path.mkdir()
    # No checkout hooks, config, runner files, sockets or shared directories.
    # Both trees were constructed exclusively from the test's regular files.
    listing = run("git", "-C", "..", "ls-tree", "-r", revision).splitlines()
    assert listing and all(row.startswith(b"100644 blob ") for row in listing)
    run("tar", "-x", "-C", path, input=run("git", "-C", "..", "archive", revision))
    expected = {row.split(b"\t", 1)[1].decode(): row.split()[2] for row in listing}
    actual = {}
    for p in path.rglob("*"):
        assert not p.is_symlink()
        if p.is_file():
            actual[str(p.relative_to(path))] = run("git", "hash-object", "--no-filters", p).strip()
    assert actual == expected, "guest tree differs from dispatch"
    for p in path.rglob("*"):
        p.chmod(0o555 if p.is_dir() else 0o444)


def image(folder, revision, paths):
    root = folder / "root"
    root.mkdir()
    for name in ["bin", "dev", "proc", "scratch", "sys"]:
        (root / name).mkdir()
    shutil.copytree("kernel/modules", root / "modules")
    shutil.copyfile(shutil.which("busybox"), root / "bin/busybox")
    for name in ["drop", "init"]:
        shutil.copyfile(name, root / name)
    for name in ["bin/busybox", "drop", "init"]:
        (root / name).chmod(0o755)
    if os.environ["TRIAL"] == "network":
        shutil.copy("network-probe", root / "network-probe")
    if paths:
        (root / "runner-paths").write_text(paths)
        shutil.copy("identity", root / "identity")
    unpack(os.environ["BASE"], root / "base")
    unpack(revision, root / "work")
    names = run("find", ".", "-print0", cwd=root)
    archive = folder / "initrd"
    archive.write_bytes(run("cpio", "-o", "-0", "-H", "newc", "--owner=0:0",
                            cwd=root, input=names))
    return archive


def boot(command, serial):
    # TCG runs as the unprivileged Actions account. wait() reaps the sole VM
    # process even on timeout. No default NIC, monitor or writable host share.
    result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            timeout=180, check=True, env={"PATH": "/usr/bin:/bin"})
    lines = result.stdout.decode("ascii", "replace").splitlines()
    for line in lines:
        if re.fullmatch(r"CIE_FAIL [a-z]+", line):
            raise RuntimeError(line)
    ids = [line[9:] for line in lines if line.startswith("CIE_BOOT ")]
    assert len(ids) == 1, "missing terminal guest receipt"
    boot_id, attached = ids[0].split()
    assert attached == serial
    markers = [line for line in lines if line.startswith("CIE_") and not line.startswith("CIE_BOOT ")]
    return str(uuid.UUID(boot_id)), markers


def attempt(label):
    revision = os.environ[label]
    volume = str(uuid.uuid4())
    serial = volume.replace("-", "")[:20]
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        assert folder.stat().st_mode & 0o777 == 0o700
        archive = folder / "initrd"
        disk = folder / "scratch.raw"
        run("mkfs.ext4", "-q", "-U", volume, "-F", disk, "32M")
        assert run("blkid", "-p", "-s", "UUID", "-o", "value", disk).strip().decode() == volume
        kernel, = Path("kernel/boot").glob("vmlinuz-*")
        command = [
            "qemu-system-x86_64", "-accel", "tcg", "-cpu", "max", "-m", "768",
            "-no-user-config", "-nodefaults", "-no-reboot", "-display", "none",
            "-serial", "stdio", "-monitor", "none", "-kernel", str(kernel),
            "-initrd", str(archive), "-append", "console=ttyS0 quiet panic=-1 net.ifnames=0",
            "-drive", f"file={disk},if=none,format=raw,id=scratch",
            "-device", f"virtio-blk-pci,drive=scratch,serial={serial}",
        ]

        def execute(paths):
            image(folder, revision, paths)
            if os.environ["TRIAL"] == "network":
                with runpy.run_path("network.py")["fixture"]() as net:
                    result = boot(net.command(command), serial)
                    hits = net.verify()
                    result[1].append("CIE_PACKETS " + " ".join(map(str, hits)))
                    return result
            return boot(command + ["-nic", "none"], serial)

        if os.environ["TRIAL"] in {"identity", "candidate"}:
            boot_id, markers = runpy.run_path("identity.py")["observe"](folder, execute)
        else:
            boot_id, markers = execute(None)

        # Read the actual backing store offline after a clean unmount.
        product = run("debugfs", "-R", "cat home/product", disk)
        assert product == (label + "\n").encode(), "wrong build output"
    assert not any(p.exists() for p in (disk, archive, folder))
    return {
        "checkout": dict(boot_id=boot_id, storage_id=volume,
                         workspace=volume + ":/work", commit=revision,
                         tree=os.environ[label + "_TREE"], clean=True, private=True),
        "destruction": dict(boot_id=boot_id, storage_id=volume,
                            terminated=True, storage_removed=True),
        "product": product.decode().strip(), "markers": markers,
    }


if __name__ == "__main__":
    assert os.getuid() != 0 and os.environ["TRIAL"] in {"lifecycle", "network", "identity", "candidate"}
    for which in (["BASE", "HEAD"] if os.environ["TRIAL"] == "lifecycle" else ["HEAD"]):
        receipt = attempt(which)
        receipt["review"] = int(os.environ["APPROVAL"])
        receipt["dispatch"] = os.environ["GITHUB_SHA"]
        receipt["run"] = int(os.environ["GITHUB_RUN_ID"])
        print("CIE_RECEIPT " + json.dumps(receipt, separators=(",", ":")), flush=True)
