"""Trusted Actions controller. The serial console is never an Actions command channel."""
import json
import os
from pathlib import Path
import re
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
    listing = run("git", "ls-tree", "-r", revision).splitlines()
    assert listing and all(row.startswith(b"100644 blob ") for row in listing)
    run("tar", "-x", "-C", path, input=run("git", "archive", revision))
    assert all(p.is_file() or p.is_dir() for p in path.rglob("*"))
    for p in path.rglob("*"):
        p.chmod(0o555 if p.is_dir() else 0o444)


def image(folder, revision):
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
    unpack(os.environ["BASE"], root / "base")
    unpack(revision, root / "work")
    names = run("find", ".", "-print0", cwd=root)
    archive = folder / "initrd"
    archive.write_bytes(run("cpio", "-o", "-0", "-H", "newc", "--owner=0:0",
                            cwd=root, input=names))
    return archive


def boot(command):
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
    return str(uuid.UUID(ids[0]))


def attempt(label):
    revision = os.environ[label]
    volume = str(uuid.uuid4())
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        archive = image(folder, revision)
        disk = folder / "scratch.raw"
        run("mkfs.ext4", "-q", "-U", volume, "-F", disk, "32M")
        assert run("blkid", "-s", "UUID", "-o", "value", disk).strip().decode() == volume
        kernel, = Path("kernel/boot").glob("vmlinuz-*")
        command = [
            "qemu-system-x86_64", "-accel", "tcg", "-cpu", "max", "-m", "768",
            "-no-user-config", "-nodefaults", "-no-reboot", "-display", "none",
            "-serial", "stdio", "-monitor", "none", "-kernel", str(kernel),
            "-initrd", str(archive), "-append", "console=ttyS0 quiet panic=-1 net.ifnames=0",
            "-drive", f"file={disk},if=virtio,format=raw",
        ]
        boot_id = boot(command + ["-nic", "none"])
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
        "product": product.decode().strip(),
    }


if __name__ == "__main__":
    assert os.getuid() != 0 and os.environ["TRIAL"] == "lifecycle"
    for which in ["BASE", "HEAD"]:
        receipt = attempt(which)
        receipt["review"] = int(os.environ["APPROVAL"])
        receipt["dispatch"] = os.environ["GITHUB_SHA"]
        receipt["run"] = int(os.environ["GITHUB_RUN_ID"])
        print("CIE_RECEIPT " + json.dumps(receipt, separators=(",", ":")), flush=True)
