"""Render a dispatch message from template.md.
Usage: render.py <track> <stages> <workspace> <nonet-cmd> [<stop time, e.g. 15:30 UTC>]"""
import pathlib, sys
track, n, ws, nonet = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
stop = sys.argv[5] if len(sys.argv) > 5 else ""
stop_line = (f"Time limit: post the final report by {stop} at the latest. Whatever @checker has accepted and you have frozen by then is the result; leave every stage folder at a revision that builds.\n" if stop else "")
sims = ""
if (pathlib.Path(ws) / "starfield-buildathon-2026/challenges" / track / "test/held.py").exists():
    sims = (f"Simulators and quarter generators: {ws}/starfield-buildathon-2026/challenges/{track}/test/"
            "world_N.py is stage N's material; open it only when stage N starts.")
t = (pathlib.Path(__file__).parent / "template.md").read_text()
print(t.replace("{TRACK}", track).replace("{N}", n).replace("{WS}", ws)
       .replace("{NONET}", nonet).replace("{SIMULATORS}\n", (sims + "\n") if sims else "")
       .replace("{STOP}\n", stop_line).replace("{STOP}", stop_line.rstrip()))
