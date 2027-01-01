# ABOUTME: Authenticate a raw Git tag before interpreting the signed fields.
# ABOUTME: Separate release and recovery authority by ref, principal and key file.
import base64
import re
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
