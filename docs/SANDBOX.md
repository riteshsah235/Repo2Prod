# Sandbox and hosting limits

Repo2Prod runs code from strangers' repositories: their install scripts, their tests and the
services it generates for them. This page explains how that code is contained, what each
host can and cannot enforce, and how to check a deployment before opening it to the public.

## What a job's code can and cannot do

Every command a job runs (an install, a test run, a golden recording, a boot check) goes
through `backend/app/sandbox/launcher.py`, a small standard-library program that isolates the
command and then replaces itself with it.

| Area | With namespaces (normal) | Basic tier (host forbids namespaces) |
| --- | --- | --- |
| Network, tests and boot checks | A private network namespace with only `127.0.0.1`. No route out, no DNS | IP sockets refused by seccomp, so local test servers and boot checks fail (the run opens as a draft); with `SANDBOX_BASIC_SOCKETS=true` the host network instead, as for installs |
| Network, installs | Only HTTPS to the package-registry allowlist, through a relay to the server's egress proxy. Everything else gets `403` | The host network: **not contained** |
| User | Unprivileged `sandbox` user; in the user-namespace variant no host root exists inside at all | Unprivileged `sandbox` user |
| Files | A private view: the server's data directory, other jobs, the app source, `/etc/secrets`, home directories and `.env` files are replaced by empty mounts; `/tmp` is the job's own | Landlock: the same paths unreadable, writes only inside the job's workspace |
| Processes | Own PID namespace: the job sees only its processes, and everything it started dies when the command ends | Leftover processes of the sandbox user are killed after each command |
| Kernel attack surface | seccomp blocks `ptrace`, `mount`, `unshare`/`setns`, new namespaces, `bpf`, `perf_event_open`, `keyctl`, `io_uring`, module loading, packet sockets and more; `no_new_privs` is set | Same |
| Server secrets | The environment is rebuilt from an allowlist (no `DATABASE_URL`, API keys or tokens); the server process is invisible | The environment is rebuilt from an allowlist; the server's `/proc` entries are unreadable |
| Resources | Per-process memory (`SANDBOX_MEMORY_MB`), process count, file size and open files; total memory of all sandbox processes (`SANDBOX_TOTAL_MEMORY_MB`); disk used by the job (`SANDBOX_DISK_MB`); wall-clock time per step and per job; output kept per command (`SANDBOX_MAX_OUTPUT_KB`) | Same |
| Caches | In production every job has its own package caches, so one repository cannot plant a poisoned package for the next | Same |
| Git metadata | The working copy's `.git` lives outside the workspace, so code cannot plant a hook, filter or fsmonitor that would run when the server later calls `git`; the server also runs git with hooks and fsmonitor turned off | Same |

The installs allowlist covers PyPI, npm, the Go module proxy, Maven Central (with Sonatype
snapshots) and the Gradle plugin portal, crates.io, RubyGems, Packagist (with the GitHub hosts
Composer downloads from), NuGet, Hex and pub.dev. Add hosts with
`SANDBOX_EGRESS_ALLOW=host1,.suffix.example`. The proxy tunnels TLS without inspecting it and
only allows port 443. When the server itself sits behind a proxy, the tunnel is chained
through it and the proxy's credentials never enter the sandbox.

### Tiers and how one is chosen

At start-up the server tries, in order:

1. **`rootns`**: the server is root with `CAP_SYS_ADMIN` (a VM, or a container run with that
   capability). Namespaces are created directly.
2. **`userns`**: the server is root without `CAP_SYS_ADMIN`, but the host lets it create a
   user namespace (most Kubernetes-style hosts: Docker's default seccomp profile blocks this,
   the `Unconfined` profile allows it). The same isolation, inside a user namespace that maps
   only the sandbox user and a throwaway setup id.
3. **`none`** (the basic tier): privilege drop, Landlock and seccomp only.

In production (`ENVIRONMENT=production`) the server refuses to run any job unless it has
namespaces and an unprivileged user. `SANDBOX_ALLOW_WEAK_ISOLATION=true` accepts the basic
tier; the table above says what that gives up. `SANDBOX_ISOLATION=namespaces` makes the
requirement explicit, and `SANDBOX_ISOLATION=basic` forces the basic tier.

`GET /api/v1/meta` reports the tier under `sandbox`, and every job report records it.

## Check a deployment: the self-test

Run this once on every new host, from the same image and settings as the server:

```bash
python -m app.sandbox.selftest            # a table; exit code 1 if a critical check failed
python -m app.sandbox.selftest --json
```

It runs real attacks through the job sandbox: an outbound connection, a DNS lookup, reading
the server's environment and data directory, reading `/etc/secrets`, writing system
directories, creating a namespace, `ptrace`, allocating past the memory limit, leaving a
daemon behind, overrunning a timeout, and fetching from an allowed and a disallowed host
during an install. Example on a host with namespaces:

```
Sandbox: user namespaces | network: private loopback only; installs reach package registries via allowlist
Ready for strangers' code: True
  PASS  outbound_tcp           blocked      no outbound connections
  PASS  dns                    blocked      no DNS (no exfiltration by lookup)
  PASS  loopback               ok           127.0.0.1 works (boot checks, local test servers)
  ...
  PASS  other_host_via_proxy   blocked      installs reach nothing else
  PASS  direct_bypass          blocked      installs cannot bypass the proxy
RESULT: secure
```

CI builds the production image and runs the self-test in it twice: under Docker's default
security profile (the basic tier, with `--no-network`) and with seccomp unconfined (the
user-namespace tier).

## Render free tier

These limits come from Render's documentation (checked December 2026) and decide how the
sandbox is configured in `render.yaml`:

| Limit | Value | What it means for Repo2Prod |
| --- | --- | --- |
| CPU and memory | 0.1 CPU, 512 MB RAM | One job at a time. The server itself uses about 150 MB, so sandboxed code gets roughly 300 MB in total (`SANDBOX_TOTAL_MEMORY_MB=300`); if a job could exceed the instance's memory, Render would kill the whole service |
| Compilers on 0.1 CPU | | Python, JavaScript and Go runs take minutes. Java, Kotlin and Rust builds can run out of time or memory; those runs end as drafts, not crashes |
| Sleep | After 15 minutes without HTTP traffic; about a minute to wake | A job running when the instance sleeps or restarts is lost; the queue's reaper marks it failed once the worker is back |
| Monthly hours | 750 instance hours per workspace | Enough for one always-on instance |
| Filesystem | Ephemeral, no persistent disk | Use Neon Postgres for the database and queue. Package caches start cold on every boot |
| Outbound traffic | Counts against the workspace's included bandwidth; ports 25, 465 and 587 blocked; "may be suspended for unusually high service-initiated traffic" | Another reason installs only reach package registries and tests reach nothing |
| Docker options | Services cannot pass `docker run` flags (capabilities, seccomp profiles) | The isolation tier is whatever Render's runtime allows. Run the self-test after the first deploy |
| Scaling | One instance, no SSH, no one-off jobs | The worker stays embedded in the web service |

Render's free runtime does block namespaces (checked on a real deploy in December 2026), so
the self-test reports the basic tier and jobs are refused. Two choices then: accept the basic
tier with `SANDBOX_ALLOW_WEAK_ISOLATION=true` (tests and boot checks lose localhost, so no run
reaches Ready, and installs are not contained), or run the jobs on a standalone worker with
the full sandbox and keep Render for the UI and API. The second is the recommended setup:
see [WORKER.md](WORKER.md).

## Settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `SANDBOX_RUN_AS_USER` | empty (`sandbox` in the image) | Unprivileged user for job commands; the server must run as root to switch to it |
| `SANDBOX_ISOLATION` | `auto` | `auto`, `namespaces` (refuse without) or `basic` |
| `SANDBOX_ALLOW_WEAK_ISOLATION` | `false` | Production: accept the basic tier |
| `SANDBOX_BASIC_SOCKETS` | `false` | Basic tier: allow IP sockets for builds, tests and boot checks (127.0.0.1 has no other way in); the selftest then reports outbound access as a warning |
| `SANDBOX_MEMORY_MB` | `4096` | Writable memory per process (V8 counts reserved address space, so Next.js builds need about 4 GB) |
| `SANDBOX_TOTAL_MEMORY_MB` | `0` (off) | Resident memory of all sandbox processes together |
| `SANDBOX_MAX_PROCESSES` | `2048` | Processes and threads of the sandbox user |
| `SANDBOX_DISK_MB` | `10240` | Disk a job may use |
| `SANDBOX_MAX_FILE_MB` | `1024` | Largest file a job may write |
| `SANDBOX_MAX_OUTPUT_KB` | `1024` | Output kept per command |
| `SANDBOX_EGRESS_ALLOW` | empty | Extra hosts installs may reach |
| `SANDBOX_SHARED_CACHE` | on outside production | Share package caches between jobs |
| `STEP_TIMEOUT_SECONDS` / `JOB_TIMEOUT_SECONDS` | `300` / `900` | Wall-clock limits |

## What the sandbox does not do

- It shares the host kernel. A kernel exploit that survives the seccomp filter would escape
  it; a microVM (Firecracker, gVisor via `SANDBOX_BACKEND=docker` with
  `SANDBOX_DOCKER_RUNTIME=runsc`) removes that risk where the host allows it.
- Allowed registries can serve anything their users publish, and GitHub hosts are reachable
  during PHP installs. A malicious package can still run inside the sandbox; it just cannot
  reach anything else.
- CPU is not capped per job beyond wall-clock time; on a shared single instance one job at a
  time (`WORKER_CONCURRENCY=1`) is the control.
