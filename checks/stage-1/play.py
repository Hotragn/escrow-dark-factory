"""Gate G2/G3: play held-out quarters (world_1 simulator) against a service; audit each.

    python play.py BASE_URL KICKOFF_CHECKOUT SEED [SEED...] [--largest]
Prints per seed: loss, audit result (any WorldError = broken run), calls, slowest response.
A broken rule, late answer (> 1 s) or misreport is a blocking finding (R3 R4 R11 R53 R54).
"""
import sys, time, pathlib, json

args = [x for x in sys.argv[1:] if not x.startswith("--")]
base, kickoff, seeds = args[0], pathlib.Path(args[1]), [int(s) for s in args[2:]]
sys.path.insert(0, str(kickoff / "challenges/exposure/test"))
import world_1 as w  # noqa: E402

for seed in seeds:
    q = w.make_quarter(seed, **(w.largest() if "--largest" in sys.argv else {}))
    svc = w.Http(base)
    t = time.monotonic()
    row = {"seed": seed, "largest": "--largest" in sys.argv}
    try:
        world = w.World(q, svc)
        world.play()
        w.audit(world)
        row.update(loss=world.result.loss, broke=None)
    except Exception as e:  # noqa: BLE001
        row.update(loss=None, broke=f"{type(e).__name__}: {e}"[:400])
    row.update(calls=svc.calls, slowest=round(svc.slowest, 3), wall=round(time.monotonic() - t, 1))
    svc.close()
    print(json.dumps(row), flush=True)
