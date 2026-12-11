"""Sandbox launcher: isolates one command, then execs it. Standard library only.

The server runs this file as a separate process (``python -I -S launcher.py``) with the job's
environment and a JSON spec in R2P_SANDBOX_SPEC. Depending on what the host allows it builds:

* ``rootns``  the server is root with CAP_SYS_ADMIN: new mount, network, PID, IPC and UTS
              namespaces, then the command drops to the unprivileged sandbox user.
* ``userns``  root without CAP_SYS_ADMIN (a typical PaaS container): the same namespaces inside
              a new user namespace in which only the sandbox user and a throwaway setup user
              exist, so no host root is reachable from inside.
* ``none``    no namespaces: privilege drop, Landlock and seccomp only.

In every mode the command gets: its own session, rlimits, no_new_privs, a seccomp filter
that blocks kernel-attack and namespace syscalls, and (when the kernel has it) a Landlock
ruleset that only lets it write to its own workspace. With namespaces, the network is a
private loopback; installs reach the package-registry allowlist through a relay to the
server's egress proxy (a Unix socket), and nothing else.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import json
import os
import platform
import resource
import select
import signal
import socket
import struct
import sys
import threading

CLONE_NEWNS = 0x00020000
CLONE_NEWUTS = 0x04000000
CLONE_NEWIPC = 0x08000000
CLONE_NEWUSER = 0x10000000
CLONE_NEWPID = 0x20000000
CLONE_NEWNET = 0x40000000
CLONE_NEWCGROUP = 0x02000000
CLONE_NEWTIME = 0x00000080
NS_FLAGS = (
    CLONE_NEWNS
    | CLONE_NEWUTS
    | CLONE_NEWIPC
    | CLONE_NEWUSER
    | CLONE_NEWPID
    | CLONE_NEWNET
    | CLONE_NEWCGROUP
    | CLONE_NEWTIME
)

MS_RDONLY = 1
MS_NOSUID = 2
MS_NODEV = 4
MS_NOEXEC = 8
MS_REMOUNT = 32
MS_BIND = 4096
MS_REC = 16384
MS_PRIVATE = 1 << 18

PR_SET_PDEATHSIG = 1
PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2

_libc = ctypes.CDLL(None, use_errno=True)
_libc.syscall.restype = ctypes.c_long
_libc.mount.argtypes = [ctypes.c_char_p] * 3 + [ctypes.c_ulong, ctypes.c_char_p]
_libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4


class SetupError(Exception):
    pass


def _check(ret: int, what: str) -> int:
    if ret < 0:
        err = ctypes.get_errno()
        raise SetupError(f"{what}: {os.strerror(err)}")
    return ret


def _prctl(option: int, arg: int = 0, arg3: int = 0) -> None:
    _check(_libc.prctl(option, arg, arg3, 0, 0), "prctl")


def _setsid() -> None:
    try:
        os.setsid()
    except OSError:  # already a session leader
        pass


def _mount(src: str | None, target: str, fstype: str | None, flags: int, data: str | None = None):
    _check(
        _libc.mount(
            src.encode() if src else None,
            target.encode(),
            fstype.encode() if fstype else None,
            flags,
            data.encode() if data else None,
        ),
        f"mount {target}",
    )


# ---------------------------------------------------------------------------------- seccomp
_ARCH = {
    # machine: (AUDIT_ARCH, {name: nr})
    "x86_64": (
        0xC000003E,
        {
            "ptrace": 101,
            "process_vm_readv": 310,
            "process_vm_writev": 311,
            "mount": 165,
            "umount2": 166,
            "pivot_root": 155,
            "unshare": 272,
            "setns": 308,
            "bpf": 321,
            "perf_event_open": 298,
            "keyctl": 250,
            "add_key": 248,
            "request_key": 249,
            "kexec_load": 246,
            "kexec_file_load": 320,
            "init_module": 175,
            "finit_module": 313,
            "delete_module": 176,
            "reboot": 169,
            "swapon": 167,
            "swapoff": 168,
            "acct": 163,
            "userfaultfd": 323,
            "open_by_handle_at": 304,
            "name_to_handle_at": 303,
            "iopl": 172,
            "ioperm": 173,
            "quotactl": 179,
            "settimeofday": 164,
            "clock_settime": 227,
            "chroot": 161,
            "io_uring_setup": 425,
            "io_uring_enter": 426,
            "io_uring_register": 427,
            "fanotify_init": 300,
            "syslog": 103,
            "open_tree": 428,
            "move_mount": 429,
            "fsopen": 430,
            "fsconfig": 431,
            "fsmount": 432,
            "fspick": 433,
            "mount_setattr": 442,
            "vhangup": 153,
            "lookup_dcookie": 212,
            "uselib": 134,
            "socket": 41,
            "clone": 56,
            "clone3": 435,
        },
    ),
    "aarch64": (
        0xC00000B7,
        {
            "ptrace": 117,
            "process_vm_readv": 270,
            "process_vm_writev": 271,
            "mount": 40,
            "umount2": 39,
            "pivot_root": 41,
            "unshare": 97,
            "setns": 268,
            "bpf": 280,
            "perf_event_open": 241,
            "keyctl": 219,
            "add_key": 217,
            "request_key": 218,
            "kexec_load": 104,
            "kexec_file_load": 294,
            "init_module": 105,
            "finit_module": 273,
            "delete_module": 106,
            "reboot": 142,
            "swapon": 224,
            "swapoff": 225,
            "acct": 89,
            "userfaultfd": 282,
            "open_by_handle_at": 265,
            "name_to_handle_at": 264,
            "quotactl": 60,
            "settimeofday": 170,
            "clock_settime": 112,
            "chroot": 51,
            "io_uring_setup": 425,
            "io_uring_enter": 426,
            "io_uring_register": 427,
            "fanotify_init": 262,
            "syslog": 116,
            "open_tree": 428,
            "move_mount": 429,
            "fsopen": 430,
            "fsconfig": 431,
            "fsmount": 432,
            "fspick": 433,
            "mount_setattr": 442,
            "vhangup": 58,
            "socket": 198,
            "clone": 220,
            "clone3": 435,
        },
    ),
}
_SPECIAL = {"socket", "clone", "clone3"}
RET_ALLOW = 0x7FFF0000


def _ret_errno(code: int) -> int:
    return 0x00050000 | code


def build_seccomp(block_inet: bool) -> tuple[list[tuple[int, int, int, int]], str]:
    """A BPF program: deny dangerous syscalls, namespaces, packet sockets (and optionally IP)."""
    machine = platform.machine()
    if machine not in _ARCH:
        return [], f"seccomp skipped: unsupported architecture {machine}"
    audit_arch, nr = _ARCH[machine]
    ld, jeq, jge, jset, ret = 0x20, 0x15, 0x35, 0x45, 0x06
    eperm = _ret_errno(errno.EPERM)
    prog: list[tuple[int, int, int, int]] = [
        (ld, 0, 0, 4),  # arch
        (jeq, 1, 0, audit_arch),
        (ret, 0, 0, eperm),
        (ld, 0, 0, 0),  # syscall number
    ]
    if machine == "x86_64":  # x32 ABI numbers alias the 64-bit ones
        prog += [(jge, 0, 1, 0x40000000), (ret, 0, 0, eperm)]
    for name, number in nr.items():
        if name not in _SPECIAL:
            prog += [(jeq, 0, 1, number), (ret, 0, 0, eperm)]
    # clone3 hides its flags behind a pointer: ENOSYS makes libc fall back to clone().
    prog += [(jeq, 0, 1, nr["clone3"]), (ret, 0, 0, _ret_errno(errno.ENOSYS))]
    prog += [
        (jeq, 0, 4, nr["clone"]),
        (ld, 0, 0, 16),  # args[0] low word = flags
        (jset, 0, 1, NS_FLAGS),
        (ret, 0, 0, eperm),
        (ret, 0, 0, RET_ALLOW),
    ]
    sock_tail: list[tuple[int, int, int, int]] = [(jeq, 0, 1, 17), (ret, 0, 0, eperm)]  # PACKET
    if block_inet:
        sock_tail += [(jeq, 1, 0, 2), (jeq, 0, 1, 10), (ret, 0, 0, _ret_errno(errno.EACCES))]
    sock_tail.append((ret, 0, 0, RET_ALLOW))
    prog += [(jeq, 0, len(sock_tail) + 1, nr["socket"]), (ld, 0, 0, 16), *sock_tail]
    prog.append((ret, 0, 0, RET_ALLOW))
    return prog, "seccomp filter on"


def install_seccomp(prog: list[tuple[int, int, int, int]]) -> None:
    if not prog:
        return
    buf = b"".join(struct.pack("HBBI", *ins) for ins in prog)
    filt = ctypes.create_string_buffer(buf)
    fprog = struct.pack("HxxxxxxP", len(prog), ctypes.addressof(filt))
    fbuf = ctypes.create_string_buffer(fprog)
    _check(
        _libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.addressof(fbuf), 0, 0),
        "seccomp",
    )


# --------------------------------------------------------------------------------- landlock
LL_EXECUTE, LL_WRITE_FILE, LL_READ_FILE, LL_READ_DIR = 1, 2, 4, 8
LL_TRUNCATE, LL_IOCTL_DEV, LL_REFER = 1 << 14, 1 << 15, 1 << 13
LL_FILE_RIGHTS = LL_EXECUTE | LL_WRITE_FILE | LL_READ_FILE | LL_TRUNCATE | LL_IOCTL_DEV


def landlock_abi() -> int:
    ret = _libc.syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    return int(ret) if ret > 0 else 0


def _handled(abi: int) -> int:
    rights = (1 << 13) - 1
    if abi >= 2:
        rights |= LL_REFER
    if abi >= 3:
        rights |= LL_TRUNCATE
    if abi >= 5:
        rights |= LL_IOCTL_DEV
    return rights


def install_landlock(read_roots: list[str], hidden: list[str], writable: list[str]) -> str:
    """Read access to the system minus ``hidden``; write access only under ``writable``."""
    abi = landlock_abi()
    if not abi:
        return "landlock unavailable"
    handled = _handled(abi)
    size = 8 if abi < 4 else 16 if abi < 6 else 24
    attr = ctypes.create_string_buffer(struct.pack("QQQ", handled, 0, 0)[:size])
    fd = _check(
        _libc.syscall(444, attr, ctypes.c_size_t(size), ctypes.c_uint32(0)), "landlock ruleset"
    )
    read = (LL_EXECUTE | LL_READ_FILE | LL_READ_DIR) & handled
    full = handled
    hidden_set = {os.path.realpath(h) for h in hidden}

    def add(path: str, access: int) -> None:
        try:
            pfd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except OSError:
            return
        try:
            if not os.path.isdir(f"/proc/self/fd/{pfd}"):
                access &= LL_FILE_RIGHTS
            rule = ctypes.create_string_buffer(struct.pack("=Qi", access & handled, pfd))
            _libc.syscall(445, fd, 1, rule, 0)
        finally:
            os.close(pfd)

    def walk(directory: str) -> None:
        try:
            entries = list(os.scandir(directory))
        except OSError:
            return
        for entry in entries:
            path = entry.path
            if path in hidden_set:
                continue
            if any(h.startswith(path.rstrip("/") + "/") for h in hidden_set):
                if entry.is_dir(follow_symlinks=False):
                    walk(path)
                continue
            add(path, read)

    for root in read_roots:
        walk(root)
    add("/dev", read | LL_WRITE_FILE | LL_IOCTL_DEV | LL_TRUNCATE)
    add("/proc", read | LL_WRITE_FILE)
    for path in writable:
        add(path, full)
    _check(_libc.syscall(446, fd, 0), "landlock restrict")
    os.close(fd)
    return f"landlock ABI {abi} on"


# ------------------------------------------------------------------------------- namespaces
def _lo_up() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        import fcntl

        ifreq = struct.pack("16sH14x", b"lo", 0)
        flags = struct.unpack("16sH14x", fcntl.ioctl(sock, 0x8913, ifreq))[1]  # SIOCGIFFLAGS
        fcntl.ioctl(sock, 0x8914, struct.pack("16sH14x", b"lo", flags | 1))  # SIOCSIFFLAGS UP
    finally:
        sock.close()


def _setup_mounts(spec: dict) -> dict[str, int]:
    """Hide server data, secrets and other jobs; give the job a private /tmp. Returns fds kept."""
    _mount(None, "/", None, MS_REC | MS_PRIVATE)
    keep: dict[str, int] = {}
    for path in [*spec["writable"], spec["tmp"]]:
        keep[path] = os.open(path, os.O_PATH | os.O_DIRECTORY)
    if spec.get("egress_dir") and spec.get("net") == "install":
        keep["egress"] = os.open(spec["egress_dir"], os.O_PATH | os.O_DIRECTORY)
    # /tmp first: the server's data directory may itself live under /tmp (development).
    for tmp in ("/tmp", "/var/tmp"):
        if os.path.isdir(tmp):
            _mount(f"/proc/self/fd/{keep[spec['tmp']]}", tmp, None, MS_BIND)
    for hidden in spec["hide"]:
        if os.path.isdir(hidden) and not os.path.islink(hidden):
            _mount("tmpfs", hidden, "tmpfs", MS_NOSUID | MS_NODEV, "size=64k,mode=755")
        elif os.path.isfile(hidden):
            _mount("/dev/null", hidden, None, MS_BIND)
    for path in spec["writable"]:
        if not os.path.isdir(path):
            os.makedirs(path, exist_ok=True)
        _mount(f"/proc/self/fd/{keep[path]}", path, None, MS_BIND | MS_REC)
    if os.path.isdir("/dev/shm"):
        _mount("tmpfs", "/dev/shm", "tmpfs", MS_NOSUID | MS_NODEV, "size=64m,mode=1777")
    try:  # a fresh /proc shows only this sandbox's processes (refused in some containers)
        _mount("proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC)
    except SetupError:
        pass
    return keep


def _relay(port: int, egress_fd: int) -> None:
    """Loopback 127.0.0.1:port inside the sandbox -> the server's egress proxy socket."""
    target = f"/proc/self/fd/{egress_fd}/egress.sock"
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(64)

    def pump(a: socket.socket, b: socket.socket) -> None:
        try:
            while True:
                ready, _, _ = select.select([a, b], [], [], 300)
                if not ready:
                    return
                for src in ready:
                    data = src.recv(65536)
                    if not data:
                        return
                    (b if src is a else a).sendall(data)
        except OSError:
            return
        finally:
            a.close()
            b.close()

    def serve() -> None:
        while True:
            conn, _ = server.accept()
            up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                up.connect(target)
            except OSError:
                conn.close()
                up.close()
                continue
            threading.Thread(target=pump, args=(conn, up), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()


# -------------------------------------------------------------------------------- the child
def _exec_command(spec: dict, in_namespace: bool) -> None:
    """Runs in the final child: drop privileges, confine, exec. Never returns."""
    try:
        _setsid()
        if os.geteuid() == 0 and spec.get("uid") is not None:
            os.setgroups([])
            os.setresgid(spec["gid"], spec["gid"], spec["gid"])
            os.setresuid(spec["uid"], spec["uid"], spec["uid"])
        for name, value in spec["limits"].items():
            limit = getattr(resource, name)
            with contextlib.suppress(ValueError, OSError):
                resource.setrlimit(limit, (value, value))
        try:
            os.chdir(spec["cwd"])
        except OSError as exc:
            raise SetupError(f"cannot enter {spec['cwd']}: {exc}") from exc
        _prctl(PR_SET_NO_NEW_PRIVS, 1)
        notes = []
        if spec.get("landlock", True):
            notes.append(
                install_landlock(["/"], spec["hide"], [*spec["writable"], spec["tmp"]])
                if not in_namespace or spec.get("landlock_in_ns", True)
                else "landlock skipped"
            )
        prog, note = build_seccomp(block_inet=spec.get("block_inet", False))
        notes.append(note)
        install_seccomp(prog)
        if spec.get("report"):
            sys.stderr.write("[sandbox] " + "; ".join(notes) + "\n")
            sys.stderr.flush()
        env = dict(os.environ)
        os.execvpe(spec["command"][0], spec["command"], env)
    except FileNotFoundError as exc:
        name = exc.filename.decode() if isinstance(exc.filename, bytes) else exc.filename
        sys.stderr.write(f"[sandbox] command not found: {name or spec['command'][0]}\n")
        os._exit(127)
    except BaseException as exc:
        sys.stderr.write(f"[sandbox] setup failed: {exc}\n")
        os._exit(126)


def _wait_status(status: int) -> int:
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    if os.WIFSIGNALED(status):
        return 128 + os.WTERMSIG(status)
    return 1


def _pid1(spec: dict) -> None:
    """PID 1 of the sandbox: set up, run the command, reap; exiting kills everything left."""
    try:
        _prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
        keep = _setup_mounts(spec)
        _lo_up()
    except BaseException as exc:
        sys.stderr.write(f"[sandbox] namespace setup failed: {exc}\n")
        os._exit(125)
    child = os.fork()
    if child == 0:
        for fd in keep.values():
            os.close(fd)
        _exec_command(spec, in_namespace=True)
    if spec.get("net") == "install" and "egress" in keep:
        try:
            _relay(spec["relay_port"], keep["egress"])
        except OSError as exc:
            sys.stderr.write(f"[sandbox] egress relay failed: {exc}\n")
    code = 1
    while True:
        try:
            pid, status = os.waitpid(-1, 0)
        except ChildProcessError:
            break
        if pid == child:
            code = _wait_status(status)
            break
    os._exit(code)


def _forward_exit(pid: int) -> None:
    while True:
        try:
            _, status = os.waitpid(pid, 0)
            break
        except InterruptedError:
            continue
    os._exit(_wait_status(status))


def run(spec: dict) -> None:
    mode = spec["mode"]
    if mode == "none":
        _exec_command(spec, in_namespace=False)
    flags = CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWIPC | CLONE_NEWUTS | CLONE_NEWPID
    _setsid()
    if mode == "rootns":
        os.unshare(flags)
        pid = os.fork()
        if pid == 0:
            _pid1(spec)
        _forward_exit(pid)
    # userns: the parent (host root) writes the id maps of a child in a new user namespace.
    ready_r, ready_w = os.pipe()
    go_r, go_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(ready_r)
        os.close(go_w)
        try:
            _prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
            os.unshare(flags | CLONE_NEWUSER)
            os.write(ready_w, b"1")
            if os.read(go_r, 1) != b"1":
                os._exit(125)
            os.setresgid(0, 0, 0)
            os.setresuid(0, 0, 0)
        except BaseException as exc:
            sys.stderr.write(f"[sandbox] user namespace setup failed: {exc}\n")
            os._exit(125)
        inner = os.fork()
        if inner == 0:
            _pid1(spec)
        _forward_exit(inner)
    os.close(ready_w)
    os.close(go_r)
    ok = b"0"
    if os.read(ready_r, 1) == b"1":
        uid, gid, setup = spec["uid"], spec["gid"], spec["setup_id"]
        try:
            with open(f"/proc/{pid}/uid_map", "w") as fh:
                fh.write(f"0 {setup} 1\n{uid} {uid} 1\n")
            with open(f"/proc/{pid}/gid_map", "w") as fh:
                fh.write(f"0 {setup} 1\n{gid} {gid} 1\n")
            ok = b"1"
        except OSError as exc:
            sys.stderr.write(f"[sandbox] writing id maps failed: {exc}\n")
    os.write(go_w, ok)
    _forward_exit(pid)


if __name__ == "__main__":
    run(json.loads(os.environ.pop("R2P_SANDBOX_SPEC")))
