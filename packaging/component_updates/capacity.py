"""Budget data staging and the executable system volume separately."""

from dataclasses import dataclass
import os
import stat
from pathlib import Path

from .manifest import require

# The K2 writable root is small. Leave space for the OS, rescue and journal writes.
# Archive staging on the separate data volume keeps its existing 32 MiB reserve.
SYSTEM_RESERVE = 8 << 20
INODE_RESERVE = 256
BLOCK = 4096


@dataclass
class Cost:
    bytes: int = 0
    inodes: int = 0

    def add(self, size, block=BLOCK):
        self.bytes += max(1, (size + block - 1) // block) * block
        self.inodes += 1

    def require_available(self, directory):
        info = os.statvfs(directory)
        require(info.f_frsize * info.f_bavail >= SYSTEM_RESERVE + self.bytes,
                'Insufficient free space for component runtime')
        require(info.f_favail >= INODE_RESERVE + self.inodes,
                'Insufficient free inodes for component runtime')


def tree_cost(root):
    # Charge each path, even on compressed or hard-linked build hosts. A
    # symlink consumes an inode and cannot lead this walk to another tree.
    result = Cost()
    pending = [Path(root)]
    while pending:
        path = pending.pop()
        info = path.lstat()
        size = info.st_size
        if stat.S_ISDIR(info.st_mode):
            children = list(path.iterdir())
            # Host directory sizes can understate the target's dirent cost.
            size = max(size, 24 + sum(12 + len(os.fsencode(p.name)) for p in children))
            pending.extend(children)
        result.add(size)
    return result


def enrollment(build, runtime, free_bytes=None, free_inodes=None, extra_bytes=0, extra_inodes=0):
    """Size a new system overlay and two more generations of the same size."""
    require((free_bytes is None) == (free_inodes is None),
            'Supply both available system bytes and inodes')
    for value in (free_bytes, free_inodes, extra_bytes, extra_inodes):
        require(value is None or type(value) is int and value >= 0, 'Invalid enrollment capacity')
    system = tree_cost(build / 'rootfs')
    generation = tree_cost(runtime)
    budget = dict(
        system_overlay_bytes=system.bytes, system_overlay_inodes=system.inodes,
        generation_bytes=generation.bytes, generation_inodes=generation.inodes,
        extra_system_bytes=extra_bytes, extra_system_inodes=extra_inodes,
        reserve_bytes=SYSTEM_RESERVE, reserve_inodes=INODE_RESERVE,
        required_system_bytes=system.bytes + 2 * generation.bytes + extra_bytes + SYSTEM_RESERVE,
        required_system_inodes=system.inodes + 2 * generation.inodes + extra_inodes + INODE_RESERVE,
        capacity_checked=free_bytes is not None)
    if free_bytes is not None:
        require(free_bytes >= budget['required_system_bytes'], 'Insufficient system space for three sets')
        require(free_inodes >= budget['required_system_inodes'], 'Insufficient system inodes for three sets')
    return budget
