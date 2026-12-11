# Running jobs on a standalone worker

Render's free plan runs containers without Linux namespaces, so jobs there get only the
basic sandbox: no service can bind a socket for the boot check, and package installs are
not limited to the registry allowlist (see [SANDBOX.md](SANDBOX.md)). For full isolation,
and for real CPU, run the jobs on a VM instead and keep Render for the UI and API.

```
Browser ──> Render (UI + API, EMBEDDED_WORKER=false) ──> Neon Postgres <── Worker VM
                     └──── POST /wake (shared secret) ──────────────────────┘
```

- The API queues a job in Postgres and sends a wake-up call to the worker.
- The worker claims the job, runs it in the namespace sandbox, and writes events,
  results and the patch and zip downloads to Postgres. Nothing is stored on Render's disk.
- Between jobs the worker sleeps instead of polling, so Neon can suspend while the site is
  idle. If a wake-up call is lost, the worker still checks the queue every
  `WORKER_IDLE_POLL_SECONDS` (30 minutes by default).

## The VM

Any Linux VM with Docker works. The free option is Oracle Cloud's Always Free tier:
an Ampere A1 (arm64) instance with up to 2 OCPUs and 12 GB of memory, which is about 20
times the CPU of Render's free plan. CI builds and self-tests the image on arm64 too.

Notes for Oracle:

- Oracle can reclaim Always Free instances that stay idle for 7 days (CPU, network and
  memory below 20%). A worker that mostly waits for jobs looks idle. Upgrading the account
  to Pay As You Go keeps the Always Free resources free and stops reclamation; otherwise
  expect to restart the instance now and then.
- Open TCP port 8080 (the wake port) in the VCN security list and in the instance firewall.

## Setup

On the VM (Ubuntu 24.04 or Oracle Linux 9, with Docker and the compose plugin):

```sh
git clone https://github.com/<owner>/Repo2Prod.git && cd Repo2Prod
cp deploy/worker/worker.env.example deploy/worker/worker.env   # fill in DATABASE_URL and WORKER_WAKE_SECRET
docker compose -f deploy/worker/compose.yml up -d --build
docker compose -f deploy/worker/compose.yml exec worker python -m app.sandbox.selftest
```

The self-test must end with `RESULT: secure` and report `Sandbox: namespaces`. The compose
file sets `SANDBOX_ISOLATION=namespaces`, so the worker refuses to run code if the
namespaces are missing.

On Render, set:

| Variable | Value |
| --- | --- |
| `EMBEDDED_WORKER` | `false` |
| `WORKER_WAKE_URL` | `http://<vm-public-ip>:8080/wake` |
| `WORKER_WAKE_SECRET` | the same value as on the VM |

To update the worker, `git pull` and run the same `docker compose ... up -d --build` again.

## Why the worker gets CAP_SYS_ADMIN

The worker process is Repo2Prod's own code. It needs `CAP_SYS_ADMIN` to give each command a
private network, PID and mount namespace, and Docker's default seccomp and AppArmor profiles
would block that setup, so the compose file turns them off for the container. The launcher
then applies its own, stricter rules to every job command: it switches to the unprivileged
`sandbox` user with no capabilities, sets `no_new_privs`, and installs a seccomp filter that
blocks `mount`, `unshare`, `ptrace`, `bpf` and the rest of the list in SANDBOX.md.

The wake-up call carries only a shared secret and triggers a queue check. Someone who learns
the secret can make the worker query the database more often, and nothing else.
