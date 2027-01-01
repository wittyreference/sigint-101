# ABOUTME: Exercise the signed byte boundary and both tag grammars.
# ABOUTME: Sign even malformed messages with disposable real keys.
import base64
import subprocess

import pytest

from device_updates.signed import verify

OID = "a" * 40
NAME = "updates/course/2"
BODY = [
    "device-update 1",
    "thing: course",
    "number: 2",
    "from: " + OID,
    "back: loses",
    "missing: One answer",
    "says: Pictures",
]


def keys(path):
    for role in ("release", "recovery", "other"):
        key = path / (role + ".key")
        subprocess.run(
            ["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", key],
            check=True,
        )
        public = key.with_suffix(".key.pub").read_text().strip()
        if role == "release":
            public += " order-0"
        (path / role).write_text(f'{role} namespaces="git" {public}\n')
    return public


def tag(path, lines=BODY, name=NAME, oid=OID, role="release", namespace="git", change=None):
    head = [f"object {oid}", "type commit", f"tag {name}", "tagger Test <> 1700000000 +0000"]
    if change:
        change(head)
    data = ("\n".join([*head, "", *lines]) + "\n").encode()
    if not role:
        return data
    return data + subprocess.check_output(
        ["/usr/bin/ssh-keygen", "-q", "-Y", "sign", "-n", namespace, "-f", path / (role + ".key")],
        input=data,
    )


def replacement(public, n=1):
    return ["device-key 1", f"number: {n}", "release-key: " + public, "course: 12"]


@pytest.fixture(scope="module")
def signer(tmp_path_factory):
    path = tmp_path_factory.mktemp("keys")
    return path, keys(path)


def test_boundaries(signer):
    path, public = signer
    raw = tag(path)
    assert verify(raw, NAME, path, "course")["object"] == OID
    for fault in (
        raw + b"text",
        raw + raw[raw.index(b"-----BEGIN") :],
        raw.replace(b"a" * 40, b"b" * 40, 1),
        tag(path, role=None),
        tag(path, role="other"),
        tag(path, role="recovery"),
        tag(path, namespace="file"),
        tag(path, change=lambda h: h.append(h[0])),
        tag(path, change=lambda h: h.__setitem__(1, "type tree")),
        tag(path, change=lambda h: h.append("x" * 8192)),
    ):
        with pytest.raises(ValueError):
            verify(fault, NAME, path, "course")
    for ref, thing in [("updates/course/3", "course"), ("updates/else/2", "else"), (NAME, "else")]:
        with pytest.raises(ValueError):
            verify(raw, ref, path, thing)
    ref = "updates/keys/1"
    assert (
        verify(tag(path, replacement(public), ref, role="recovery"), ref, path, "course")["course"]
        == 12
    )
    with pytest.raises(ValueError):
        verify(tag(path, replacement(public), ref), ref, path, "course")


@pytest.mark.parametrize("rotation", [True, False])
def test_fields(signer, rotation):
    path, public = signer
    lines, name, role = (
        (replacement(public), "updates/keys/1", "recovery") if rotation else (BODY, NAME, "release")
    )

    def read(fields):
        return verify(tag(path, fields, name, role=role), name, path, "course")

    assert read(lines)["number"] == (1 if rotation else 2)
    changes = (
        ["device-key 2", "number: 2", "release-key: ssh-ed25519 AAAA", "course: 01"]
        if rotation
        else [
            "device-update 2",
            "thing: other",
            "number: 3",
            "from: " + OID[:-1],
            "back: unknown",
            "missing: " + "x" * 161,
            "says: ",
        ]
    )
    for i, field in enumerate(lines):
        before, after = lines[:i], lines[i + 1 :]
        for inserted in (
            [],
            [changes[i]],
            [field] * (5 if field.startswith(("missing", "says")) else 2),
        ):
            with pytest.raises(ValueError):
                read(before + inserted + after)
        moved = lines.copy()
        moved[i - 1], moved[i] = moved[i], moved[i - 1]
        with pytest.raises(ValueError):
            read(moved)
    if rotation:
        for bad in [
            public + " extra",
            "ssh-ed25519 " + base64.b64encode(bytes(51)).decode(),
            "ssh-ed25519 AAAA",
        ]:
            with pytest.raises(ValueError):
                read(replacement(bad))
    else:
        assert read(lines[:-1] + ["says: " + "é" * 160] * 4)
        for i, field in [
            (6, "says: x\x01"),
            (2, "number: 02"),
            (2, "number: 3"),
            (3, "from: " + OID + "  " + OID),
            (4, "back: keeps"),
            (5, "missing: "),
            (6, "says: x\u202e"),
            (6, "says: " + "x" * 161),
        ]:
            with pytest.raises(ValueError):
                read(lines[:i] + [field] + lines[i + 1 :])


def test_signed_other_device_and_number_bounds(signer):
    path, _ = signer
    for thing in ("course", "other"):
        name = f"updates/{thing}/2"
        raw = tag(path, [BODY[0], "thing: " + thing, *BODY[2:]], name)
        assert verify(raw, name, path, thing)["thing"] == thing
        if thing != "course":
            with pytest.raises(ValueError):
                verify(raw, name, path, "course")
    for number in ("1", "999999999", "0", "01", "1000000000"):
        name = "updates/course/" + number
        raw = tag(path, [*BODY[:2], "number: " + number, *BODY[3:]], name)
        if number in ("1", "999999999"):
            assert verify(raw, name, path, "course")["number"] == int(number)
        else:
            with pytest.raises(ValueError):
                verify(raw, name, path, "course")


def test_multiple_bases(signer):
    path, _ = signer
    bases = [OID, "b" * 40, "c" * 40]
    lines = [*BODY[:3], "from: " + " ".join(bases), *BODY[4:]]
    assert verify(tag(path, lines), NAME, path, "course")["from"] == bases


@pytest.mark.parametrize("message", ["   ", "one\u2028two", "one\u2029two"])
def test_bad_says(signer, message):
    path, _ = signer
    with pytest.raises(ValueError):
        verify(tag(path, [*BODY[:-1], "says: " + message]), NAME, path, "course")


@pytest.mark.parametrize("fault", ["large", "tree"])
def test_signed_header(signer, fault):
    path, _ = signer

    def change(head):
        if fault == "large":
            head[3] = head[3].replace("Test", "x" * 8192)
        else:
            head[1] = "type tree"

    with pytest.raises(ValueError):
        verify(tag(path, change=change), NAME, path, "course")
