# ABOUTME: Authenticate a raw Git tag before interpreting the signed fields.
# ABOUTME: Separate release and recovery authority by ref, principal and key file.
import base64
import os
import re
import resource
import shlex
import subprocess
import tempfile
import unicodedata

NUMBER = r"[1-9][0-9]{0,8}"
HEX = r"[0-9a-f]{40}"
BEGIN = b"-----BEGIN SSH SIGNATURE-----"
END = b"-----END SSH SIGNATURE-----"


def require(ok):
    if not ok:
        raise ValueError("invalid update")


def release_key(public, order=0):
    require(re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}", public))
    wire = base64.b64decode(public[12:], validate=True)
    require(wire.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"))
    return f'release namespaces="git" {public} order-{order}\n'


def key_order(keys):
    line = (keys / "release").read_text()
    match = re.search(rf" order-(0|{NUMBER})\n?$", line)
    return int(match[1]) if match else 0


def verify(raw, name, keys, thing):
    require(len(raw) <= 8192 and raw.count(BEGIN) == raw.count(END) == 1)
    data, marker, armor = raw.partition(BEGIN)
    require(
        data.endswith(b"\n") and re.fullmatch(rb"\n(?:[A-Za-z0-9+/=]+\n)+" + END + b"\n", armor)
    )
    rotation = name.startswith("updates/keys/")
    role = "recovery" if rotation else "release"
    with tempfile.NamedTemporaryFile() as sig:
        sig.write(marker + armor)
        sig.flush()
        result = subprocess.run(
            [
                "/usr/bin/ssh-keygen",
                "-Y",
                "verify",
                "-f",
                keys / role,
                "-I",
                role,
                "-n",
                "git",
                "-s",
                sig.name,
            ],
            input=data,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            env={},
        )
        require(result.returncode == 0)

    return parse(data, name, thing)


def parse(data, name, thing):
    rotation = name.startswith("updates/keys/")
    require(len(data) <= 8192 and BEGIN not in data and END not in data)
    header, sep, text = data.decode().partition("\n\n")
    match = re.fullmatch(
        rf"object ({HEX})\ntype commit\ntag {re.escape(name)}\ntagger [^\n<>]* <[^<>\n]*> "
        r"[0-9]+ [+-][0-9]{4}",
        header,
    )
    require(match and sep)
    number = name.rsplit("/", 1)[-1]
    require(re.fullmatch(NUMBER, number))
    require(name == f"updates/{'keys' if rotation else thing}/{number}")
    info = {"object": match[1], "number": int(number)}
    if rotation:
        key = re.fullmatch(
            rf"device-key 1\nnumber: {number}\nrelease-key: (.+)\n"
            rf"course: (0|{NUMBER})\n",
            text,
        )
        require(key)
        return dict(info, release=release_key(key[1], number), course=int(key[2]))

    require(all(c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp") for c in text))
    fields = re.fullmatch(
        rf"device-update 1\nthing: {re.escape(thing)}\nnumber: {number}\n"
        rf"from: ({HEX}(?: {HEX})*)\nback: (keeps|loses)\n"
        r"((?:missing: .{1,160}\n){0,4})((?:says: .{1,160}\n){1,4})",
        text,
    )
    require(fields and (fields[2] == "loses") == bool(fields[3]))
    info.update({"thing": thing, "from": fields[1].split(), "back": fields[2]})
    for field, lines in zip(("missing", "says"), fields.group(3, 4)):
        info[field] = [line.partition(": ")[2] for line in lines.splitlines()]
        require(all(line.strip() for line in info[field]))
    return info


REPOSITORY = "https://github.com/wittyreference/sigint-101.git"


def limit():
    resource.setrlimit(resource.RLIMIT_FSIZE, (200 * 1024**2,) * 2)


GH = "/usr/bin/gh"


def publisher_env():
    return dict(HOME=os.environ["HOME"], PATH="/usr/bin")


def git(path, *args, protocol="https", data=None, gh=GH):
    env = dict(
        PATH="/usr/bin",
        HOME="/dev/null",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL=protocol,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_CEILING_DIRECTORIES=str(path.parent),
    )
    helper = []
    if args[0] == "push":
        env.update(publisher_env())
        helper = ["-c", f"credential.helper=!{shlex.quote(str(gh))} auth git-credential"]
    return subprocess.run(
        [
            "/usr/bin/git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "gc.auto=0",
            "-c",
            "maintenance.auto=false",
            "-c",
            "transfer.fsckObjects=true",
            "-c",
            "fetch.writeCommitGraph=false",
            "-c",
            "http.lowSpeedLimit=1000",
            "-c",
            "http.lowSpeedTime=60",
            *helper,
            *args,
        ],
        cwd=path,
        env=env,
        timeout=1800 if args[0] in ("fetch", "clone") else 120,
        preexec_fn=limit,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if args[0] == "fetch" else subprocess.DEVNULL,
        input=data,
        stdin=subprocess.DEVNULL if data is None else None,
    ).stdout
