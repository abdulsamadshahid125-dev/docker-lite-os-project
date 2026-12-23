# Docker Lite Container

A minimal container runtime written in Python for the Operating Systems course.
It shows how Docker works internally by using only Linux kernel features:
namespaces, chroot and cgroups.

> Educational project. It is not a replacement for Docker.

## Specification (Features)

| # | Feature | OS concept | Kernel feature |
|---|---------|-----------|----------------|
| 1 | Process isolation: the container has its own PIDs, the shell is PID 1 | Process management | PID namespace (`CLONE_NEWPID`) |
| 2 | Own hostname inside the container | Isolation | UTS namespace (`CLONE_NEWUTS`) |
| 3 | Own list of mounts, nothing leaks to the host | File systems | Mount namespace (`CLONE_NEWNS`) |
| 4 | Own root filesystem (Alpine Linux) | File systems | `chroot` |
| 5 | Memory limit | Memory management | cgroup v2 `memory.max` |
| 6 | CPU limit | CPU scheduling | cgroup v2 `cpu.max` |
| 7 | Process count limit (stops fork bombs) | Process management | cgroup v2 `pids.max` |
| 8 | Basic `/dev` devices (null, zero, random, ...) | Device files | `tmpfs` + `mknod` |
| 9 | Automatic cleanup of the cgroup when the container exits | Resource management | `rmdir` on cgroupfs |

## How it works

1. `unshare(CLONE_NEWPID)` creates a new PID namespace for the children of the process.
2. `fork()` creates the child. In the new namespace it becomes PID 1.
3. The child calls `unshare(CLONE_NEWNS | CLONE_NEWUTS)` for its own mounts and hostname.
4. Mounts are made private so nothing leaks to the host.
5. The child puts itself into a new cgroup and sets memory, CPU and pids limits.
6. `chroot` changes the root directory to the Alpine rootfs and `/proc` and `/dev` are mounted.
7. `execvp` replaces the child with the requested command (for example `/bin/sh`).
8. The parent waits for the child, removes the cgroup and returns the exit code.

System calls used: `fork`, `waitpid`, `execvp`, `unshare`, `mount`, `chroot`, `chdir`, `mknod`, `sethostname`.

## Requirements

- Linux with cgroup v2 (tested on Ubuntu under WSL2, kernel 6.18)
- Python 3.9+
- `curl`, `tar`, `sudo`
- Root privileges

## Setup

```bash
git clone https://github.com/abdulsamadshahid125-dev/docker-lite-os-project.git
cd docker-lite-os-project
chmod +x setup-rootfs.sh
./setup-rootfs.sh          # downloads the Alpine root filesystem into ./rootfs
```

## Usage

```bash
sudo python3 minidocker.py run [--mem MB] [--cpu PERCENT] [--pids N] <command> [args]
```

Defaults: `--mem 256`, `--cpu 100` (percent of one core), `--pids 100`.

```bash
sudo python3 minidocker.py run /bin/sh
```

## Demo

Isolation:
```bash
sudo python3 minidocker.py run /bin/sh
# inside the container:
cat /etc/os-release     # Alpine Linux
ls /home                # empty, host files are hidden
hostname                # container
ps                      # only the container processes
```

Memory limit (the process is killed when it goes over the limit):
```bash
sudo python3 minidocker.py run --mem 50 /bin/sh -c 'x=$(head -c 200000000 /dev/zero | tr "\000" a); echo finished'
echo "host exit code: $?"      # 247 = killed by SIGKILL, "finished" is not printed
sudo python3 minidocker.py run --mem 1000 /bin/sh -c 'x=$(head -c 200000000 /dev/zero | tr "\000" a); echo finished'
echo "host exit code: $?"      # 0, "finished" is printed
```

Process limit:
```bash
sudo python3 minidocker.py run --pids 5 /bin/sh -c 'for i in 1 2 3 4 5 6 7 8; do sleep 3 & done; wait'
# "can't fork" errors appear
```

CPU limit (a busy loop is held at about 20% of one core). Use two terminals.

Terminal 1:
```bash
sudo python3 minidocker.py run --cpu 20 /bin/sh
# inside the container:
while :; do :; done &
```

Terminal 2:
```bash
top -bn1 | head -12                              # %CPU of "sh" is about 20
cat /sys/fs/cgroup/minidocker/ctr-*/cpu.stat     # nr_throttled keeps growing
```

Then type `exit` in terminal 1 to stop the container.

## Project structure

```
docker-lite-os-project/
  minidocker.py      # the container runtime
  setup-rootfs.sh    # downloads the Alpine root filesystem
  README.md
```

## Limitations

- Linux only, needs root.
- `chroot` is simpler but weaker than `pivot_root` used by real Docker.
- No network isolation (the container shares the host network).
- No image layers, no registry, no volumes.

## Possible future work

- `pivot_root` instead of `chroot`
- Network namespace with a virtual ethernet pair
- Commands like `ps`, `stop` and `logs`
- Volumes using bind mounts

## Credits

Inspired by the talk "Containers From Scratch" by Liz Rice (DockerCon 2017).
The code in this repository was written and tested for this course project.
