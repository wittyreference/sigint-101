#!/bin/sh
# ABOUTME: Install isolated publisher commands from an administrator-reviewed copy.
# ABOUTME: An optional staging root lets packaging tests inspect every installed file.
set -eu
PATH=/usr/bin
export PATH
prefix=${1:-}/usr/local
lib=$prefix/lib/device-updates
cd "$(dirname "$0")"
echo "Installing the update publisher."
install -d -m 0755 "$lib" "$prefix/bin"
for file in release.py signed.py; do
    install -m 0644 "$file" "$lib/$file"
    sha256sum "$lib/$file"
done
for cmd in make-update-key release-update; do
    install -m 0755 /dev/stdin "$prefix/bin/$cmd" <<EOF
#!/bin/sh
exec /usr/bin/python3 -I /usr/local/lib/device-updates/release.py $cmd "\$@"
EOF
    sha256sum "$prefix/bin/$cmd"
done
echo "Installed both publisher commands."
