#!/bin/sh
set -eu

usage() {
    cat <<'EOF'
Usage: ./install.sh [--prefix PREFIX]

Build and install the lolblood release binary.

The default prefix is $HOME/.local. PREFIX may also be set in the environment;
the command-line option takes precedence.
EOF
}

prefix=${PREFIX:-"$HOME/.local"}
while [ "$#" -gt 0 ]; do
    case $1 in
        --prefix)
            if [ "$#" -lt 2 ]; then
                echo "install.sh: --prefix needs a directory" >&2
                exit 2
            fi
            prefix=$2
            shift 2
            ;;
        --prefix=*)
            prefix=${1#--prefix=}
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "install.sh: unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [ -z "$prefix" ]; then
    echo "install.sh: prefix must not be empty" >&2
    exit 2
fi
if ! command -v blood >/dev/null 2>&1; then
    echo "install.sh: blood compiler not found in PATH" >&2
    exit 1
fi

repo_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
mkdir -p "$prefix/bin"
bin_dir=$(CDPATH='' cd -- "$prefix/bin" && pwd)
tmp_dir=$(mktemp -d "$bin_dir/.lolblood-install.XXXXXX")

cleanup() {
    rm -rf "$tmp_dir"
}
trap cleanup 0
trap 'exit 1' 1 2 3 15

(
    cd "$repo_dir"
    blood build --release -o "$tmp_dir/lolblood"
)
chmod 755 "$tmp_dir/lolblood"
mv -f "$tmp_dir/lolblood" "$bin_dir/lolblood"
printf 'Installed %s\n' "$bin_dir/lolblood"
