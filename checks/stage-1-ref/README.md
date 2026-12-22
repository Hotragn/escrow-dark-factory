# Stage 1 reference measurement (second seal, after the stage-1 probe seal)
ref_service.py: the §14 starting policy (R62) as an in-process stand-in service, played by the
world_1 simulator and audited by world_1.audit. Run with the kickoff venv python:
  python -I ref_service.py <kickoff checkout> <seed...> [--largest]
Gives the reference loss per held-out seed (stage-1/seeds.json); measured once per stage.
