# Extract the distribution kernel into the job directory. Do not install or
# load any modules on the runner. A software CPU needs no access to /dev/kvm.
set -euo pipefail
trap 'echo "guest prerequisite failed on line $LINENO"' ERR
export LC_ALL=C
sudo apt-get -qq -o Acquire::Retries=3 update
sudo apt-get -qq --no-install-recommends install qemu-system-x86 busybox-static cpio e2fsprogs kmod zstd iproute2 iptables
mkdir kernel
cd kernel
image=$(apt-cache pkgnames linux-image- | grep -E '^linux-image-6[.]8[.]0-[0-9]+-generic$' | sort -V | tail -1)
[[ $image =~ ^linux-image-[0-9.-]+-generic$ ]]
version=${image#linux-image-}
echo "Ubuntu guest kernel $version"
apt-get -qq download "$image" "linux-modules-$version"
for pkg in *.deb; do dpkg-deb -x "$pkg" .; done
chmod u+r "boot/vmlinuz-$version"
if [[ -d usr/lib/modules && ! -e lib ]]; then ln -s usr/lib lib; fi
depmod -b "$PWD" "$version"
mkdir modules
# Collect only these drivers and their dependencies, in insertion order.
modprobe -d "$PWD" -S "$version" --show-depends -a virtio_pci virtio_blk virtio_net ext4 |
  awk '$1 == "insmod" && !seen[$2]++ {print $2}' > drivers
i=0
while read -r file; do
  i=$((i+1))
  target=$(printf "modules/%03d.ko" "$i")
  case "$file" in
    *.zst) zstd -qd "$file" -o "$target";;
    *.xz) xz -dc "$file" > "$target";;
    *.ko) cp "$file" "$target";;
    *) exit 1;;
  esac
done < drivers
cd ..
cc -O2 -static -Wall -Werror drop.c -o drop
if [[ -f identity.c ]]; then cc -O2 -static -Wall -Werror identity.c -o identity; fi
if [[ -f network-probe.c ]]; then cc -O2 -static -Wall -Werror network-probe.c -o network-probe; fi
