"""nonet-check: run the official `harness run` with a substitute for isolated mode.

Why: on this box containers on a user-defined Docker network cannot reach each other,
so the harness's isolated mode (service + runner on an `--internal` network) fails
before any check runs. A container that joins another container's network namespace
does work here.

What changes (and nothing else):
  * The per-run "internal network" becomes a holder container started with
    `--network none`. Its namespace has only a loopback interface: no route out.
  * Every service the harness starts in isolated mode (the stage under test and any
    upgrade source) joins that namespace with `--network container:<holder>`, keeps
    `--cpus 2 --memory 3g`, and gets its own PORT (8080, then 8081, ...). Its base URL
    is http://127.0.0.1:<port>.
  * The runner containers (health probes, pytest) already receive `--network <network>`
    from the harness, so passing `container:<holder>` puts them in the same namespace.
  * When the harness removes the network, the holder container is removed instead.
  * report.json / summary.json gain one key, "environment", naming the substitute.

Same arguments as `python -m harness run`. Mode is always isolated; `--mode host` is
refused because the substitute only replaces isolated mode.
"""
from __future__ import annotations

import os
import pathlib
import sys

ENVIRONMENT = ("environment: nonet substitute for isolated mode "
               "(no outbound network, 2 vCPU, 3 GiB)")
REPORT_TAG = "nonet substitute for isolated mode (no outbound network, 2 vCPU, 3 GiB)"
HOLDER_PREFIX = "container:"
FIRST_PORT = 8080


def install(dd, rp, runner_image: str) -> dict:
    """Monkeypatch the harness modules in place. Returns the port table (for tests)."""
    ports: dict[str, int] = {}
    original_run = dd._run                       # pylint: disable=protected-access
    original_start = dd.start_service
    original_write = rp.write

    def ensure_internal_network(name: str = dd.INTERNAL_NETWORK) -> str:
        holder = f"{name}-nonet"
        proc = original_run(["docker", "run", "-d", "--name", holder, "--network", "none",
                             "--cpus", "0.1", "--memory", "32m",
                             runner_image, "sleep", "infinity"], 120)
        if proc.returncode != 0 and "already in use" not in (proc.stderr or ""):
            raise dd.DockerError(f"could not start namespace holder {holder}: {proc.stderr}")
        ports.setdefault(holder, FIRST_PORT)
        return HOLDER_PREFIX + holder

    def start_service(image, *, mode=dd.HOST, name=None, network=None, env=None,
                      port=None, env_file=None):
        if mode != dd.ISOLATED:
            return original_start(image, mode=mode, name=name, network=network, env=env,
                                  port=port, env_file=env_file)
        network = network or ensure_internal_network()
        if not network.startswith(HOLDER_PREFIX):
            raise dd.DockerError(f"nonet: expected a holder namespace, got {network!r}")
        holder = network[len(HOLDER_PREFIX):]
        listen = ports.get(holder, FIRST_PORT)
        ports[holder] = listen + 1
        name = name or f"df-svc-{os.urandom(6).hex()}"
        args = ["docker", "run", "-d", "--name", name,
                "--cpus", dd.CPUS, "--memory", dd.MEMORY,
                "-e", f"PORT={listen}", "--network", network]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        if env_file:
            args += ["--env-file", env_file]
        args.append(image)
        proc = original_run(args, 120)
        if proc.returncode != 0:
            raise dd.DockerError(f"docker run failed: {proc.stderr}")
        return name, f"http://127.0.0.1:{listen}", network

    def run(args, timeout):
        if (len(args) >= 4 and args[:3] == ["docker", "network", "rm"]
                and args[3].startswith(HOLDER_PREFIX)):
            holder = args[3][len(HOLDER_PREFIX):]
            ports.pop(holder, None)
            return original_run(["docker", "rm", "-f", holder], timeout)
        return original_run(args, timeout)

    def write(path, report):
        if isinstance(report, dict) and pathlib.Path(path).name in ("report.json",
                                                                     "summary.json"):
            report = {**report, "environment": REPORT_TAG}
        return original_write(path, report)

    dd.ensure_internal_network = ensure_internal_network
    dd.start_service = start_service
    dd._run = run                                # pylint: disable=protected-access
    rp.write = write
    return ports


def normalise(argv: list[str]) -> list[str] | str:
    """Force isolated mode. Returns the new argv, or an error message."""
    out, i = [], 0
    while i < len(argv):
        word = argv[i]
        if word == "--":
            out += argv[i:]
            break
        value = None
        if word == "--mode" and i + 1 < len(argv):
            value, i = argv[i + 1], i + 2
        elif word.startswith("--mode="):
            value, i = word.split("=", 1)[1], i + 1
        else:
            out.append(word)
            i += 1
            continue
        if value != "isolated":
            return (f"nonet-check replaces isolated mode only; got --mode {value}. "
                    "Use `python -m harness run --mode host` directly for host mode.")
    return ["run", "--mode", "isolated", *out]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = pathlib.Path(os.environ.get("NONET_HARNESS_ROOT",
                                       "/workspace/darkfactory/challenge-repo")).resolve()
    if not (root / "harness" / "cli.py").is_file():
        print(f"nonet-check: no harness at {root} (set NONET_HARNESS_ROOT)", file=sys.stderr)
        return 2
    new = normalise(argv)
    if isinstance(new, str):
        print(f"nonet-check: {new}", file=sys.stderr)
        return 2
    sys.path.insert(0, str(root))
    from harness import cli, mockweb             # pylint: disable=import-outside-toplevel
    from harness import docker_driver as dd      # pylint: disable=import-outside-toplevel
    from harness import report as rp             # pylint: disable=import-outside-toplevel
    track = next((new[i + 1] for i, w in enumerate(new[:-1]) if w == "--track"), None)
    if track and mockweb.has_web(track):
        print(f"nonet-check: track {track} ships a mock web; the substitute does not "
              "cover it", file=sys.stderr)
        return 2
    install(dd, rp, cli.RUNNER_IMAGE)
    print(ENVIRONMENT, flush=True)
    return cli.main(new)


if __name__ == "__main__":
    raise SystemExit(main())
