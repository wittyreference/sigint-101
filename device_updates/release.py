# ABOUTME: Check course compatibility in a checkout and publish reviewed Git tags.
# ABOUTME: Installed commands read objects from a fresh clone without running its code.
import argparse
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

if __package__:
    from . import signed
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import signed

git = signed.git
NOTES = "device_updates/releases/course"
KEYGEN = "/usr/bin/ssh-keygen"
SYSTEM = """
sigint101/static/fonts requirements.txt
deploy/install.sh deploy/provision.sh deploy/watchdog_helper.py
deploy/patches/rtl-ais-companion.patch tests/test_rtl_ais_native.py
deploy/kiosk/sigint101-autostart.desktop deploy/kiosk/sigint101-link.desktop
deploy/kiosk/sigint101.desktop deploy/kiosk/sigint101.service deploy/kiosk/sigint101.svg
deploy/kiosk/start-kiosk.sh
deploy/desktop/apply-theme.sh deploy/desktop/boot-theme-wallpaper.png
deploy/desktop/gtk-3.0/gtk.css deploy/desktop/index.theme deploy/desktop/plymouth/sigint
deploy/desktop/sigint101-wallpaper.png deploy/desktop/themerc-override
deploy/system/50-sigint101-power.rules deploy/system/journald-sigint101.conf
deploy/system/sigint101-power deploy/system/sigint101-power-notice
deploy/system/sigint101-power-notice.service deploy/system/sigint101-power.service
deploy/system/sigint101-power.sysusers.conf
sigint101/__init__.py sigint101/battery.py sigint101/power.py sigint101/power_desktop.py
""".split()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def numbers(repo, *args):
    return {
        int(n) for n in git(repo, *args).decode().splitlines() if re.fullmatch(signed.NUMBER, n)
    }


def releases(repo):
    return (
        numbers(repo, "ls-tree", "--name-only", "HEAD:" + NOTES)
        if git(repo, "ls-tree", "HEAD", "--", NOTES)
        else set()
    )


def tags(repo, kind):
    return numbers(repo, "tag", "-l", "--format=%(refname:strip=4)", f"updates/{kind}/*")


def header(repo, commit, name):
    stamp = git(repo, "show", "-s", "--format=%ct", commit).decode().strip()
    return f"object {commit}\ntype commit\ntag {name}\ntagger Publisher <> {stamp} +0000\n\n"


# Compare bytes so even whitespace on a command remains significant.
DISPLAY_LINE = re.compile(
    rb"""[ \t]*(?:#.*|(?:step|say|echo)[ \t]+(?:"[^"$`\\]*"|'[^']*')[ \t]*)\n?"""
)


def system_changed(repo, base, commit, path):
    if path not in ("deploy/install.sh", "deploy/provision.sh"):
        return True

    def contents(revision):
        mode = git(repo, "ls-tree", revision, "--", path).split()[:1]
        if mode not in ([b"100644"], [b"100755"]):
            return None
        script = git(repo, "cat-file", "blob", f"{revision}:{path}")
        return mode, [line for line in script.splitlines(True) if not DISPLAY_LINE.fullmatch(line)]

    old = contents(base)
    return old is None or old != contents(commit)


def course(repo, number, commit):
    name = f"updates/course/{number}"
    path = f"{NOTES}/{number}"
    prefix = header(repo, commit, name) + f"device-update 1\nthing: course\nnumber: {number}\n"
    signed.require(int(git(repo, "cat-file", "-s", f"{commit}:{path}")) <= 8192)
    body = git(repo, "cat-file", "blob", f"{commit}:{path}")
    data = prefix.encode() + body
    info = signed.parse(data, name, "course")
    for base in info["from"]:
        signed.require(git(repo, "cat-file", "-t", base) == b"commit\n")
        changed = git(repo, "diff", "--name-only", "--no-renames", base, commit, "--", *SYSTEM)
        files = [
            path
            for path in changed.decode().splitlines()
            if system_changed(repo, base, commit, path)
        ]
        require(not files, "System files changed: " + ", ".join(files))
    return name, data, info


def introduced(repo, number):
    path = f"{NOTES}/{number}"
    history = git(repo, "log", "--first-parent", "--format=%H", "HEAD", "--", path).splitlines()
    require(len(history) == 1, "A release file must be added once and never edited.")
    return history[0].decode()


def check(number):
    repo = Path.cwd()
    print(f"Checking system files and progress for {number}.", flush=True)
    commit = git(repo, "rev-parse", "HEAD").decode().strip()
    _, _, info = course(repo, number, commit)
    earlier = [introduced(repo, n) for n in sorted(releases(repo)) if n < number]
    lost = False
    for base in info["from"]:
        for old in [base, *earlier]:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    Path(__file__).resolve().parents[1] / "tools/update_logbook.py",
                    old,
                    commit,
                    base,
                ],
                timeout=900,
            )
            require(result.returncode in (0, 2), "The course trial failed.")
            lost |= result.returncode == 2
    require(
        info["back"] == ("loses" if lost else "keeps"), "The back field disagrees with the trial."
    )
    print(f"Checked release {number}.")


def public(path):
    key = " ".join(path.read_text().split()[:2])
    signed.release_key(key)
    return key


def encrypted(path):
    test = subprocess.run([KEYGEN, "-y", "-P", "", "-f", path], env={}, capture_output=True)
    require(test.returncode != 0, "An empty passphrase is unsafe.")


def make_key(path):
    print("Making a release key with a passphrase.", flush=True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    pub = path.with_suffix(".pub")
    require(not any(os.path.lexists(p) for p in (path, pub)), "Key already exists.")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        key = Path(tmp) / "key"
        subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-C", "", "-f", key], env={}, check=True)
        encrypted(key)
        os.link(key, path)
        os.link(key.with_suffix(".pub"), pub)
    print(public(pub), flush=True)
    subprocess.run([KEYGEN, "-lf", pub], env={}, check=True)
    print("Made the key. Keep its fingerprint.")


def show(data):
    # Insert display breaks only. Keep every field, including the Git header.
    for line in data.decode().split("\n")[:-1]:
        if line.startswith(("object ", "from: ")):
            print(line.split()[0] + " ")
            print(" \n".join(line.split()[1:]))
            continue
        width = 0
        for char in line:
            size = 2 if unicodedata.east_asian_width(char) in "WF" else 1
            if width + size > 46:
                print()
                width = 0
            print(char, end="")
            width += size
        print()
    sys.stdout.flush()


def rotate(repo, args, folder):
    order = max(tags(repo, "keys"), default=0) + 1
    last = max(tags(repo, "course") & releases(repo), default=0)
    name = f"updates/keys/{order}"
    commit = git(repo, "rev-parse", "HEAD").decode().strip()
    key = public(args.replace_key)
    data = (
        header(repo, commit, name) + f"device-key 1\nnumber: {order}\n"
        f"release-key: {key}\ncourse: {last}\n"
    ).encode()
    signed.parse(data, name, "course")
    if not args.signature:
        with open(f"device-key-{order}", "xb") as out:
            out.write(data)
        print(f"Wrote device-key-{order} for offline signing.")
        return
    recovery = public(folder / "recovery.pub")
    require(key != recovery, "Use separate keys.")
    (repo / "recovery").write_text(f'recovery namespaces="git" {recovery}\n')
    raw = data + args.signature.read_bytes()
    signed.verify(raw, name, repo, "course")
    show(data)
    require(input("Publish this key? ").strip() == "yes", "Cancelled.")
    return name, raw


def sign(repo, key):
    pending = releases(repo) - tags(repo, "course")
    require(len(pending) == 1, "Expected exactly one untagged release.")
    number = pending.pop()
    name, data, _ = course(repo, number, introduced(repo, number))
    (repo / "release").write_text(signed.release_key(public(key.with_suffix(".pub"))))
    encrypted(key)
    show(data)
    signature = subprocess.run(
        [KEYGEN, "-q", "-Y", "sign", "-f", key, "-n", "git"],
        input=data,
        stdout=subprocess.PIPE,
        env={},
        check=True,
    ).stdout
    return name, data + signature


def check_login(gh):
    require(os.access(gh, os.X_OK), "GitHub CLI is missing. Install gh and run gh auth login.")
    status = subprocess.run(
        [gh, "auth", "status"],
        env=signed.publisher_env(),
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
    require(status.returncode == 0, "GitHub CLI is not signed in. Run gh auth login.")


def publish(args, repository, protocol, key, gh):
    print(
        "Reading main to prepare a key change."
        if args.replace_key
        else "Checking main to sign and publish a release.",
        flush=True,
    )
    if not args.replace_key or args.signature:
        check_login(gh)
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        git(
            repo,
            "clone",
            "-q",
            "--no-checkout",
            "--branch",
            "main",
            "--template=",
            repository,
            ".",
            protocol=protocol,
        )
        result = rotate(repo, args, key.parent) if args.replace_key else sign(repo, key)
        if result is None:
            return
        name, raw = result
        oid = git(repo, "mktag", data=raw).decode().strip()
        signed.verify(raw, name, repo, "course")
        ref = "refs/tags/" + name
        git(repo, "push", repository, oid + ":" + ref, protocol=protocol, gh=gh)
        remote = git(repo, "ls-remote", "--refs", repository, ref, protocol=protocol)
        require(remote == f"{oid}\t{ref}\n".encode(), "Could not confirm the public tag.")
        print(f"Published and checked {name}.")


def main(argv, repository=signed.REPOSITORY, protocol="https", gh=signed.GH):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("number")
    commands.add_parser("make-update-key")
    release = commands.add_parser("release-update")
    release.add_argument("--replace-key", type=Path)
    release.add_argument("--signature", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            signed.require(re.fullmatch(signed.NUMBER, args.number))
            return check(int(args.number))
        require(
            sys.stdin.isatty()
            and sys.stdout.isatty()
            and not any(
                k in os.environ
                for k in (
                    "TMUX",
                    "CLAUDECODE",
                    "CLAUDE_CODE_ENTRYPOINT",
                    "CODEX_THREAD_ID",
                    "CODEX_CI",
                    "CODEX_SANDBOX",
                )
            ),
            "Use your own terminal outside tmux or an agent session.",
        )
        key = Path.home() / ".ssh/device-update"
        if args.command == "make-update-key":
            return make_key(key)
        require(not args.signature or args.replace_key, "Supply --replace-key.")
        publish(args, repository, protocol, key, gh)
    except subprocess.CalledProcessError as error:
        if error.cmd[0] == KEYGEN:
            sys.exit("Stopped: ssh-keygen could not use the key.")
        sys.exit(f"Stopped: {Path(error.cmd[0]).name} failed.")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Stopped: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])
