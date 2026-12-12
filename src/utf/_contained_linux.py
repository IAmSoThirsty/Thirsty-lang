"""Run a language host in a transient Linux cgroup v2 service."""

from __future__ import annotations

import json
import os
import secrets
import socket
import struct
import subprocess
import sys
from math import ceil, inf, isfinite
from pathlib import Path
from time import monotonic, sleep

_SYSTEMD_RUN = "/usr/bin/systemd-run"
_SYSTEMCTL = "/usr/bin/systemctl"
_START_TIMEOUT = 15
_POLL_INTERVAL = 0.1
_MAX_CONFIG_BYTES = 48 * 1024**2  # Linux's 6 MiB exec limit plus JSON escaping.
_FRAME = struct.Struct("!I")
_PEER = struct.Struct("=iII")


class LinuxContainmentDeadline(TimeoutError):
    """The absolute deadline elapsed before the service completed."""


def _wall_left(deadline: float | None) -> float:
    if deadline is None:
        return inf
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise LinuxContainmentDeadline(
            "execution stopped: containment wall deadline exceeded"
        )
    return remaining


def _startup_left(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("timed out starting the Linux containment service")
    return remaining


def _peer(channel: socket.socket) -> tuple[int, int]:
    if sys.platform != "linux":
        raise OSError("Linux peer credentials are unavailable")
    pid, uid, _ = _PEER.unpack(
        channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEER.size)
    )
    return int(pid), int(uid)


def _take(channel: socket.socket, size: int, deadline: float) -> bytes:
    data = bytearray()
    while len(data) < size:
        channel.settimeout(_startup_left(deadline))
        part = channel.recv(min(size - len(data), 65536))
        if not part:
            raise OSError("Linux containment control connection closed during startup")
        data.extend(part)
    return bytes(data)


def _read_frame(channel: socket.socket, limit: int, deadline: float) -> bytes:
    (size,) = _FRAME.unpack(_take(channel, _FRAME.size, deadline))
    if size > limit:
        raise ValueError("Linux containment control frame exceeds its size limit")
    return _take(channel, size, deadline)


def _write_frame(channel: socket.socket, data: bytes, deadline: float) -> None:
    channel.settimeout(_startup_left(deadline))
    channel.sendall(_FRAME.pack(len(data)))
    channel.settimeout(_startup_left(deadline))
    channel.sendall(data)


def _verified_service_peer(
    listener: socket.socket,
    launch: subprocess.Popen[bytes],
    unit: str,
    manager_env: dict[str, str],
    uid: int,
    deadline: float,
) -> socket.socket:
    while launch.poll() is None:
        listener.settimeout(min(_POLL_INTERVAL, _startup_left(deadline)))
        try:
            connection, _ = listener.accept()
        except TimeoutError:
            continue
        verified = False
        try:
            pid, peer_uid = _peer(connection)
            if peer_uid == uid:
                while True:
                    result = subprocess.run(
                        [
                            _SYSTEMCTL,
                            "--user",
                            "show",
                            "--property=MainPID",
                            "--value",
                            unit,
                        ],
                        env=manager_env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        timeout=_startup_left(deadline),
                        check=False,
                    )
                    main_pid = result.stdout.strip()
                    if result.returncode != 0 or main_pid not in {b"", b"0"}:
                        verified = (
                            result.returncode == 0 and main_pid == str(pid).encode()
                        )
                        break
                    sleep(min(_POLL_INTERVAL, _startup_left(deadline)))
            if verified:
                return connection
        finally:
            if not verified:
                connection.close()
    raise OSError("Linux containment could not start a transient systemd user service")


def _wait_for_service(launch: subprocess.Popen[bytes], deadline: float | None) -> int:
    while True:
        try:
            status = launch.wait(timeout=min(_POLL_INTERVAL, _wall_left(deadline)))
        except subprocess.TimeoutExpired:
            continue
        _wall_left(deadline)
        return status if status >= 0 else 128 - status


def _finish_service(
    launch: subprocess.Popen[bytes], unit: str, manager_env: dict[str, str]
) -> None:
    # Closing the owner connection ends the bootstrap, which makes systemd
    # retire the cgroup. Ask the manager directly if that confirmation stalls.
    try:
        launch.wait(timeout=2)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        subprocess.run(
            [_SYSTEMCTL, "--user", "stop", unit],
            env=manager_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
            start_new_session=True,
        )
        launch.wait(timeout=3)
    except subprocess.TimeoutExpired as error:
        if launch.poll() is None:
            launch.kill()
            launch.wait(timeout=3)
            raise OSError(
                "could not confirm Linux containment service shutdown"
            ) from error


def run_linux_contained(
    command: list[str], *, memory_bytes: int | None, deadline: float | None
) -> int:
    """Start the workload after a user systemd service has applied its limits."""
    if sys.platform != "linux":
        raise OSError("Linux cgroup containment requires Linux")
    _wall_left(deadline)
    uid = os.geteuid()
    runtime_dir = f"/run/user/{uid}"
    if not Path(runtime_dir, "systemd", "private").is_socket():
        raise OSError("Linux containment requires a running systemd user manager")
    manager_env = {
        "XDG_RUNTIME_DIR": runtime_dir,
        "LANG": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
    }
    name = f"thirsty-contain-{secrets.token_hex(16)}"
    unit = f"{name}.service"
    service = [
        _SYSTEMD_RUN,
        "--user",
        "--quiet",
        "--pipe",
        "--wait",
        "--collect",
        "--service-type=exec",
        "--expand-environment=no",
        f"--unit={unit}",
        "-p",
        "KillMode=control-group",
        "-p",
        "KillSignal=SIGKILL",
        "-p",
        "ProtectControlGroups=yes",
        "-p",
        "OOMPolicy=kill",
        "-p",
        "TimeoutStartSec=15s",
        "-p",
        "TimeoutStopSec=5s",
    ]
    if memory_bytes is not None:
        service.extend(("-p", f"MemoryMax={memory_bytes}", "-p", "MemorySwapMax=0"))
    if deadline is not None:
        left = _wall_left(deadline)
        if left < (2**64 - 1) / 1_000_000:
            service.extend(("-p", f"RuntimeMaxSec={ceil(left * 1_000_000)}us"))
    # Give systemd only the bootstrap identity. Keep guest arguments, including
    # authority tokens, and the caller's environment out of the unit metadata.
    service.extend(
        (
            "--",
            sys.executable,
            "-I",
            "-B",
            "-u",
            "-X",
            "utf8",
            "-m",
            "utf._contained_linux",
            name,
            str(os.getpid()),
            str(uid),
        )
    )
    config = json.dumps(
        (command, os.getcwd(), dict(os.environ), memory_bytes, deadline)
    ).encode()
    if len(config) > _MAX_CONFIG_BYTES:
        raise ValueError(
            "Linux containment command and environment exceed the startup size limit"
        )

    started_by = min(
        deadline if deadline is not None else inf, monotonic() + _START_TIMEOUT
    )
    launch = None
    try:
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind("\0" + name)
            listener.listen(8)
            _wall_left(deadline)
            launch = subprocess.Popen(service, env=manager_env, start_new_session=True)
            with _verified_service_peer(
                listener, launch, unit, manager_env, uid, started_by
            ) as owner:
                _write_frame(owner, config, started_by)
                failure = _read_frame(owner, 4096, started_by)
                _wall_left(deadline)
                if failure:
                    raise OSError(
                        f"Linux containment setup failed: {failure.decode('utf-8', 'replace')}"
                    )
                return _wait_for_service(launch, deadline)
    except subprocess.TimeoutExpired as error:
        _wall_left(deadline)
        raise OSError(
            "systemd user manager did not answer during containment setup"
        ) from error
    except OSError:
        _wall_left(deadline)
        raise
    finally:
        if launch is not None and launch.poll() is None:
            _finish_service(launch, unit, manager_env)


def _verify_cgroup(name: str, memory_bytes: int | None) -> None:
    if sys.platform != "linux":
        raise OSError("Linux cgroup containment requires Linux")
    memberships = Path("/proc/self/cgroup").read_text(encoding="utf-8").splitlines()
    path = next((line[3:] for line in memberships if line.startswith("0::/")), "")
    if not path.endswith(f"/{name}.service"):
        raise OSError("expected a dedicated unified cgroup v2 service")
    cgroup = Path("/sys/fs/cgroup", path.lstrip("/"))
    if not os.statvfs(cgroup).f_flag & os.ST_RDONLY:
        raise OSError("cgroup controls are writable inside the service")
    if memory_bytes is None:
        return
    maximum = (cgroup / "memory.max").read_text(encoding="ascii").strip()
    swap_maximum = (cgroup / "memory.swap.max").read_text(encoding="ascii").strip()
    oom_group = (cgroup / "memory.oom.group").read_text(encoding="ascii").strip()
    if not maximum.isdecimal() or not 0 < int(maximum) <= memory_bytes:
        raise OSError("the kernel did not apply the requested cgroup memory ceiling")
    if swap_maximum != "0" or oom_group != "1":
        raise OSError(
            "the kernel did not disable swap and enable group-wide OOM cleanup"
        )


def _wait_for_child(
    child: subprocess.Popen[bytes], owner: socket.socket, deadline: float | None
) -> int:
    while True:
        status = child.poll()
        interval = min(_POLL_INTERVAL, _wall_left(deadline))
        if status is not None:
            return status if status >= 0 else 128 - status
        owner.settimeout(interval)
        try:
            owner.recv(1)
            # The protocol sends no data after launch. EOF means the controlling
            # process is gone; ending the service kills every remaining member.
            return 125
        except TimeoutError:
            continue


def _bootstrap(name: str, parent_pid: int, uid: int) -> int:
    if sys.platform != "linux":
        raise OSError("Linux cgroup containment requires Linux")
    startup_deadline = monotonic() + _START_TIMEOUT
    with socket.socket(socket.AF_UNIX) as owner:
        owner.settimeout(_startup_left(startup_deadline))
        owner.connect("\0" + name)
        if _peer(owner) != (parent_pid, uid):
            return 125
        try:
            command, cwd, env, memory_bytes, deadline = json.loads(
                _read_frame(owner, _MAX_CONFIG_BYTES, startup_deadline)
            )
            if deadline is not None and (
                type(deadline) not in (int, float) or not isfinite(deadline)
            ):
                raise ValueError("invalid absolute deadline")
            _verify_cgroup(name, memory_bytes)
            _wall_left(deadline)
            # If the owner has already closed its side, do not start a child.
            owner.setblocking(False)
            try:
                owner.recv(1)
                return 125
            except BlockingIOError:
                pass
            _startup_left(startup_deadline)
            _wall_left(deadline)
            child = subprocess.Popen(command, cwd=cwd, env=env, close_fds=True)
            _write_frame(owner, b"", startup_deadline)
        except LinuxContainmentDeadline:
            return 124
        except (OSError, ValueError, TypeError) as error:
            failure = (
                str(error).encode("utf-8", "replace")[:4096] or b"unknown setup error"
            )
            try:
                _write_frame(owner, failure, startup_deadline)
            except OSError:
                pass
            return 125
        try:
            return _wait_for_child(child, owner, deadline)
        except LinuxContainmentDeadline:
            return 124
        except ConnectionError:
            return 125


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(125)
    try:
        sys.exit(_bootstrap(sys.argv[1], int(sys.argv[2]), int(sys.argv[3])))
    except (OSError, ValueError):
        sys.exit(125)
