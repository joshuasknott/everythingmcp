# Run an offline ACP agent in Docker

Use this opt-in profile for a trusted, self-contained Linux image that speaks ACP v1 over standard input and output. For cloud logins, browser tools or project folders, choose a [different profile](agents.md). Hitch leaves existing profiles and grants unchanged.

1. Use a trusted Docker CLI and local Linux engine. Hitch connects directly through `/var/run/docker.sock` on Unix or the local `docker_engine` named pipe on Windows. It ignores Docker contexts and remote engines.
2. Prepare the image independently. Its default entry point must work offline as UID and GID 65534 with a read-only root, no declared volumes and a fresh 64 MiB temporary home in `/tmp`. Keep secrets, private files and login state out of the image. Check the image identity and contents yourself. A digest identifies bytes without establishing trust.
3. In **Agents → Add agent → Offline ACP in Docker**, supply the absolute path to `docker` or `docker.exe` and the full image ID from `docker image inspect --format '{{.Id}}' YOUR_IMAGE`. A local repository reference ending in `@sha256:` and 64 lowercase hex digits also works.
4. Select **Check agent → Run check**. Hitch opens a fresh session with no prompt. Pick an advertised model or leave the model fields empty for the agent default. **Review connection → Add profile** saves a private profile. Grant only selected apps permission to use it.

Each check and task uses a new [Docker container](https://docs.docker.com/reference/cli/docker/container/create/). Hitch disables pulls, networking, host mounts, shared tools, privilege escalation and Linux capabilities. It limits the container to 1 CPU, 1 GiB of RAM and 128 processes. It supplies no host credentials. The agent can still read the prompt and any handoff content you approve. Only use an engine, host and image you trust.

If the engine or image is unavailable or Hitch cannot confirm its restrictions, the request fails. It never falls back to starting a host agent. On cancellation or completion Hitch removes the container and checks for leftovers. If the engine becomes unavailable or Hitch is killed, review `docker ps -a --filter label=io.withhitch.offline` before retrying. Check which sessions are still active before removing any abandoned container.

The [manual Linux check](../.github/workflows/docker-acp.yml) installs the package on a disposable runner. It builds a static fixture from source, probes its runtime permissions, verifies an ACP reply and cancels a deliberately unresponsive turn. The fixture uses no live AI service.
