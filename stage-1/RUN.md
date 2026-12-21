# Exposure — stage 1

Build and start (from this folder):

```sh
docker build -t exposure-s1 . && docker run --rm -e PORT=8080 -p 8080:8080 exposure-s1
```

- `PORT` (default 8080) is the port the service listens on inside the container.
- State lives in `/data` inside the container (snapshot plus write-ahead log, fsynced before
  every response). It survives `docker restart` and `docker kill` of the same container; mount a
  volume on `/data` (`-v exposure-data:/data`) to keep it across containers as well.
- No network access is needed at run time: Python standard library only.
- `GET /health` answers `200` once state has been loaded.
- `EXPOSURE_PLANNER=reference` switches plans to the §14 starting policy (default: improved).
