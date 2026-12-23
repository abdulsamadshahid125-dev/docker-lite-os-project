#!/usr/bin/env python3
# minidocker.py - Stage 3: namespaces + own root filesystem + cgroup limits

import os        # OS system calls: fork, waitpid, exec, chroot, mknod
import sys       # command line arguments
import stat      # file type constants (used to create device files)
import socket    # used to change the hostname
import ctypes    # lets Python call C library functions directly

# The Alpine root filesystem lives in the "rootfs" folder next to this script.
ROOTFS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rootfs")

# cgroup v2 is mounted here. Each container gets its own sub-folder.
CGROUP_ROOT = "/sys/fs/cgroup"
CGROUP_BASE = os.path.join(CGROUP_ROOT, "minidocker")

# libc is the Linux C library. unshare() and mount() are kernel
# system calls, and we reach them through libc.
libc = ctypes.CDLL("libc.so.6", use_errno=True)

# Namespace flags (fixed numbers defined by the Linux kernel)
CLONE_NEWNS  = 0x00020000   # mount namespace: separate list of mounts
CLONE_NEWUTS = 0x04000000   # UTS namespace: separate hostname
CLONE_NEWPID = 0x20000000   # PID namespace: separate process IDs

# Mount flags
MS_REC     = 0x4000         # recursive: apply to everything under the path
MS_PRIVATE = 0x40000        # private: changes do not propagate to the host


def check(ret, name):
    # A C function returns 0 on success. Anything else is a failure,
    # so we turn it into a readable Python error.
    if ret != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"{name} failed: {os.strerror(err)}")


def unshare(flags):
    # unshare = "give this process its own private copy of these resources"
    check(libc.unshare(flags), "unshare")


def mount(source, target, fstype, flags=0):
    # mount = attach a filesystem to a directory
    src = source.encode() if source else None   # C needs bytes, None means NULL
    fst = fstype.encode() if fstype else None
    check(libc.mount(src, target.encode(), fst, ctypes.c_ulong(flags), None), "mount")


def write_file(path, value):
    # cgroups are controlled by writing text into special files
    with open(path, "w") as f:
        f.write(value)


def enable_controllers(cgroup_path):
    # A cgroup can only hand a controller (memory, cpu, pids) down to its
    # children if the controller is listed in its cgroup.subtree_control.
    for ctrl in ("memory", "cpu", "pids"):
        try:
            write_file(os.path.join(cgroup_path, "cgroup.subtree_control"), "+" + ctrl)
        except OSError:
            pass    # already enabled, or not available on this system


def setup_cgroup(name, mem_mb, cpu_percent, max_pids):
    # Make sure the controllers can be used by our sub-folders.
    enable_controllers(CGROUP_ROOT)
    os.makedirs(CGROUP_BASE, exist_ok=True)
    enable_controllers(CGROUP_BASE)

    # Creating a folder inside the cgroup filesystem creates a new cgroup.
    path = os.path.join(CGROUP_BASE, name)
    os.makedirs(path, exist_ok=True)

    # Memory limit in bytes. If the container goes over it, the kernel
    # kills the process that is using the memory (OOM kill).
    write_file(os.path.join(path, "memory.max"), str(mem_mb * 1024 * 1024))

    # Do not allow swap, otherwise the memory limit would be easy to dodge.
    try:
        write_file(os.path.join(path, "memory.swap.max"), "0")
    except OSError:
        pass

    # CPU limit: "<quota> <period>" in microseconds.
    # 50000 100000 means 50 ms of CPU time in every 100 ms = 50% of one core.
    write_file(os.path.join(path, "cpu.max"), f"{cpu_percent * 1000} 100000")

    # Maximum number of processes (this stops fork bombs).
    write_file(os.path.join(path, "pids.max"), str(max_pids))

    # Move THIS process into the cgroup. Writing "0" means "the calling process".
    # Children created later (like our shell) stay in the same cgroup.
    write_file(os.path.join(path, "cgroup.procs"), "0")


def setup_dev():
    # The Alpine rootfs has an empty /dev. Mount a small in-memory filesystem
    # there and create the basic device files that programs expect.
    mount("tmpfs", "/dev", "tmpfs")
    devices = {
        "null":    (1, 3),    # discards everything written to it
        "zero":    (1, 5),    # endless stream of zero bytes
        "full":    (1, 7),
        "random":  (1, 8),
        "urandom": (1, 9),
        "tty":     (5, 0),
    }
    for name, (major, minor) in devices.items():
        path = "/dev/" + name
        os.mknod(path, 0o666 | stat.S_IFCHR, os.makedev(major, minor))
        os.chmod(path, 0o666)


def child(command, cg_name, opts):
    # This function runs INSIDE the container.

    # 1) Give this process its own mount list and its own hostname.
    unshare(CLONE_NEWNS | CLONE_NEWUTS)

    # 2) Make all mounts private so nothing we mount leaks to the host.
    mount(None, "/", None, MS_REC | MS_PRIVATE)

    # 3) Set the container's own hostname.
    socket.sethostname("container")

    # 4) NEW: apply the resource limits. This must happen BEFORE chroot,
    #    because /sys/fs/cgroup is not visible after we change the root.
    try:
        setup_cgroup(cg_name, opts["mem"], opts["cpu"], opts["pids"])
    except OSError as e:
        print(f"Error: could not set up cgroup limits: {e}")
        sys.exit(1)

    # 5) Change the root directory to the Alpine rootfs.
    os.chroot(ROOTFS)

    # 6) Move into the new "/".
    os.chdir("/")

    # 7) Mount a fresh /proc (inside the Alpine rootfs).
    mount("proc", "/proc", "proc")

    # 8) NEW: create /dev with the basic device files.
    setup_dev()

    # 9) Set a clean environment for the container.
    os.environ["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    os.environ["HOME"] = "/root"
    os.environ["PS1"] = "container:\\w# "

    print(f"[container] started, PID {os.getpid()}, cgroup {cg_name}")
    print(f"[container] limits: memory={opts['mem']}MB cpu={opts['cpu']}% pids={opts['pids']}")

    # 10) Replace this process with the user's command (for example /bin/sh).
    os.execvp(command[0], command)


def run(command, opts):
    # Use the parent's PID to give the cgroup a unique name.
    cg_name = f"ctr-{os.getpid()}"

    # 1) Create a new PID namespace for the CHILDREN of this process.
    unshare(CLONE_NEWPID)

    # 2) fork() makes a copy that lives in the new PID namespace (PID 1 there).
    pid = os.fork()

    if pid == 0:
        child(command, cg_name, opts)       # child: become the container
    else:
        _, status = os.waitpid(pid, 0)      # parent: wait for the child to finish

        # NEW: clean up. An empty cgroup folder can be removed with rmdir.
        try:
            os.rmdir(os.path.join(CGROUP_BASE, cg_name))
        except OSError:
            pass

        sys.exit(os.waitstatus_to_exitcode(status))   # pass its exit code on


def parse_args(argv):
    # Expected: run [--mem MB] [--cpu PERCENT] [--pids N] <command> [args]
    if len(argv) < 2 or argv[1] != "run":
        return None

    opts = {"mem": 256, "cpu": 100, "pids": 100}    # default limits
    i = 2
    while i < len(argv) and argv[i].startswith("--"):
        key = argv[i][2:]
        if key not in opts or i + 1 >= len(argv):
            return None
        try:
            opts[key] = int(argv[i + 1])
        except ValueError:
            return None
        i += 2

    command = argv[i:]
    if not command:
        return None
    return opts, command


def main():
    parsed = parse_args(sys.argv)
    if parsed is None:
        print("Usage: sudo python3 minidocker.py run [--mem MB] [--cpu PERCENT] [--pids N] <command> [args]")
        sys.exit(1)
    opts, command = parsed

    # Creating namespaces, chroot and cgroups needs root privileges.
    if os.geteuid() != 0:
        print("Error: root is required, run this with sudo")
        sys.exit(1)

    # Make sure the root filesystem has been downloaded.
    if not os.path.isdir(ROOTFS):
        print("Error: rootfs not found. Run ./setup-rootfs.sh first")
        sys.exit(1)

    run(command, opts)


if __name__ == "__main__":
    main()
