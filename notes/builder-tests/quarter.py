"""Play world_1 quarters against a running service: python3 quarter.py URL [seed] [--largest]."""
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0] + "/shim")
sys.path.insert(0, "/workspace/escrow-run/submit/starfield-buildathon-2026/challenges/exposure/test")

import world_1 as w  # noqa: E402


def main():
    url = sys.argv[1]
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    sizes = w.largest() if "--largest" in sys.argv else {}
    if sizes:
        sizes = {"deployments": sizes["deployments"], "teams": sizes["teams"],
                 "packages": sizes["packages"], "advisories": sizes["advisories"],
                 "days": sizes["days"]}
    q = w.make_quarter(seed, **sizes)
    svc = w.Http(url)
    world = w.World(q, svc)
    start = time.monotonic()
    while not world.finished():
        world.step()
        if world.day % 15 == 0:
            world.replay_last()
            w.audit(world)
    w.audit(world)
    print(f"seed {seed}: loss {world.result.loss} days {world.result.days} calls {svc.calls} "
          f"slowest {svc.slowest:.3f}s total {time.monotonic() - start:.1f}s")


if __name__ == "__main__":
    main()
