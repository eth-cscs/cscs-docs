---
name: cscs-filesystem
description: "File systems on the Alps clusters of CSCS: which ones the current cluster mounts, what the paths /users, /capstor, /iopsstor and /ritom are, the difference between Store (a file system with a policy) and Capstor (the storage hardware), the variables $SCRATCH, $STORE and $PROJECT, and how to read the output of the quota command. Use when deciding where data, builds or environments go on Alps, when a write fails with 'Disk quota exceeded', when files disappeared from scratch, when a command hangs or gives 'Permission denied' on a file system, or when the user asks how much space or how many files they have left."
---

# File systems on Alps

Every path on Alps has two names, and they mean different things:

* The **file system** is the role of the path: Home, Scratch, Store, or Datacache on the Machine Learning Platform.
  It sets the quota, the cleanup policy and the backup.
* The **storage system** is the hardware that holds the data: Vadret, Capstor, Iopsstor or Ritom.
  It sets the technology (Lustre or VAST) and the performance.

In a path, the first component is the storage system and the second is the file system:
`/capstor/store` is Store on Capstor, `/capstor/scratch` is Scratch on Capstor, and `/iopsstor/scratch` is Scratch on Iopsstor.

Details are in the documentation: [file systems](https://docs.cscs.ch/storage/filesystems/), [Alps storage](https://docs.cscs.ch/alps/storage/) and the [storage guide](https://docs.cscs.ch/guides/storage/).

## Store and Capstor

These two names are often confused.

* **Capstor** is the largest storage system: Lustre on hard disks, built for large sequential reads and writes.
  It holds Scratch (`/capstor/scratch`) and Store (`/capstor/store`), and also areas that are not for general use, such as `/capstor/apps` and `/capstor/archive`.
  "On Capstor" says nothing about the policy: files in `/capstor/scratch` are deleted after 30 days without access, and files in `/capstor/store` are backed up and never deleted while the project is active.
  Always name the file system as well as the storage system.
* **Store** is the file system for the data of a project: results, datasets and software that must be kept and shared with the other members of the project.
  Its path is `/capstor/store/<tenant>/<customer>/<group_id>`, for example `/capstor/store/cscs/userlab/g152`:
  the tenant is almost always `cscs`, the customer is the contract (`userlab`, `swissai`, `2go`, ...), and `group_id` is the Linux group of the project.
  It has a hard quota per project, a daily backup to tape, and no cleanup.
  Store has fewer Lustre metadata servers than Scratch: do not use it for the input and output of jobs, or for builds.
* `$STORE` and `$PROJECT` are two names for the same path: the Store of the user's **primary** project, the group printed by `id -gn`.
  A user can be in several projects: `id -Gn` lists the groups, and the user can write to the Store of each project that has one.
* `$STORE` and `$PROJECT` are not set on every cluster (for example on Clariden).
  Then find the Store of a project from its group:

```console
$ ls -d /capstor/store/cscs/*/$(id -gn)
/capstor/store/cscs/userlab/g152
```

## The paths

| Path | File system | Storage system | Technology | Quota | Cleanup | Backup |
|---|---|---|---|---|---|---|
| `/users/$USER` | Home | Vadret | VAST over NFS | 50 GB and 500,000 files per user | none | snapshots of the last 7 days in `$HOME/.snapshot` |
| `/capstor/scratch/cscs/$USER` | Scratch | Capstor | Lustre, hard disks | 150 TB and 1 million files per user, soft | files not accessed for 30 days | none |
| `/iopsstor/scratch/cscs/$USER` | Scratch | Iopsstor | Lustre, NVMe | 50 TB and 50 million files per user, soft | files not accessed for 14 days | none |
| `/ritom/scratch/cscs/$USER` | Scratch | Ritom | VAST over NFS | 300 TB and 10 million files per user, soft | files not accessed for 30 days | none |
| `/capstor/store/cscs/<customer>/<group_id>` | Store | Capstor | Lustre, hard disks | per project, hard | none | daily, to tape |
| `/iopsstor/datacache/cscs/<customer>/<group_id>` | Datacache (Machine Learning Platform) | Iopsstor | Lustre, NVMe | per project, on request | none | none |

* **Vadret** holds only Home.
  It is the same on every cluster, so x86-64 and aarch64 clusters see the same files.
  It is the slowest of the four: do not run jobs that read or write a lot from Home.
* **Capstor**: see [Store and Capstor](#store-and-capstor).
  Its Scratch suits large files and sequential I/O, such as checkpoints.
* **Iopsstor** is smaller and faster than Capstor, on NVMe drives, for many small or random reads and writes, such as training datasets.
  It is the Scratch of the Machine Learning Platform (Clariden, Bristen), and is also mounted on some other clusters, such as Santis.
* **Ritom** is VAST, served over NFS rather than a parallel file system.
  It is the Scratch of the HPC Platform (Daint, Eiger) and of Beverin.
  Applications that use MPI-IO on it need [some settings](https://docs.cscs.ch/guides/storage/#ref-guides-storage-vast-ritom).
* **`$SCRATCH_OLD`** is set on clusters whose Scratch moved from Capstor to Ritom.
  It points to the previous Scratch, `/capstor/scratch/cscs/$USER`, which is still mounted and still cleaned up after 30 days.
  Write new data to `$SCRATCH`, and move what is still needed from `$SCRATCH_OLD`.
* The soft quota of Scratch can be exceeded for a grace period of two weeks, after which it acts as a hard quota.
  On Home and Store, writes fail at the limit, with `Disk quota exceeded`.
* Cleanup removes files, but leaves the directories.
  Do not touch files, or update their access time in any other way, to keep them from being cleaned up: CSCS checks for this.
  Move data that must be kept to Store.
* A path that is not in this table, such as `/capstor/archive`, `/iopsstor/store` or `/mchstor*`, is not a general-purpose file system.
  Do not guess its policy: read the documentation of the cluster, or ask the user.

## Which file systems this cluster mounts

The login nodes and the compute nodes of a cluster mount the same file systems, so checking on a login node is enough.
The `CLUSTER_NAME` variable is the name of the cluster.

Start with the `filesystems` probe of the `cscs-cluster-probes` skill.
It is installed next to this skill, so its script is `../cscs-cluster-probes/scripts/probe.sh`, relative to the directory that contains this file (`$SKILL` below):

```console
$ $SKILL/../cscs-cluster-probes/scripts/probe.sh --live --format json filesystems
```

It reports one entry for each path that `$HOME`, `$SCRATCH`, `$SCRATCH_OLD`, `$STORE` and `$PROJECT` point to:

| Field | Meaning |
|---|---|
| `variables` | The variables that point to the path. `$STORE` and `$PROJECT` share one entry. |
| `filesystem` | `home`, `scratch` or `store`: the row of the table above that gives the policy. |
| `previous_location` | `true` for `$SCRATCH_OLD`. |
| `path` | The path of the user who runs the probe. |
| `storage` | `vadret`, `capstor`, `iopsstor` or `ritom`. |
| `technology`, `fstype` | `VAST` and `nfs`, or `Lustre` and `lustre`. |

A variable that is not set has no entry: on Clariden, for example, the probe reports only Home and Scratch.
`--intended` instead of `--live` reports the configuration that the documentation shows; if the two differ, tell the user what applies now.

If the probe is not installed, tell the user that the `cscs-cluster-probes` skill can be installed from <https://docs.cscs.ch/agents/>, and read the variables with `env | grep -E '^(HOME|SCRATCH|SCRATCH_OLD|STORE|PROJECT)='`.
Without access to a cluster, read the `filesystems` probe in <https://docs.cscs.ch/generated/clusters/CLUSTER/results.json>, with `CLUSTER` replaced by the name of the cluster.

The probe does not list file systems that no variable points to.
A cluster can mount more Scratch file systems than the one in `$SCRATCH`: Clariden also mounts Capstor and Ritom Scratch, and Santis also mounts Iopsstor Scratch.
To list every mount:

```console
$ findmnt -t lustre,nfs,nfs4 --noheadings --output TARGET,FSTYPE
/capstor/scratch/cscs    lustre
/capstor/store/cscs      lustre
/iopsstor/datacache/cscs lustre
/iopsstor/scratch/cscs   lustre
/ritom/scratch           nfs
/users                   nfs
```

Use `findmnt` with `--output`, not `mount` or `df`: their output contains the addresses of the storage servers, which do not belong in files, issues or messages.
On VAST (`/users` and `/ritom`), `df` reports the whole file system, not the quota of the user.

## Checking usage with quota

`quota`, in `/usr/local/bin` on the login nodes of every cluster, prints the usage and the limits of every file system path of the user.
It takes a few seconds, and needs no arguments.
`-u` is for administrators, and `-d` currently prints the same table.

```console
$ quota
Retrieving data ...

User: alice
Usage data updated on: 2026-12-03 10:27:11
+------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
|                                             |                 Quota                 |                  Files                   |
+------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
| Directory                          | FS     |   Used |    % |  Grace | Quota limit  |     Used |    % |   Grace  | Files limit |
+------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
| /iopsstor/scratch/cscs/alice       | LUSTRE |  49.8G |  0.1 |      - |        50.0T |      513 |  0.0 |    -     |    50000000 |
| /capstor/store/cscs/userlab/g174   | LUSTRE |   9.6T |  6.4 |      - |       150.0T |   535490 | 53.5 |    -     |     1000000 |
| /capstor/store/cscs/userlab/g152   | LUSTRE |  84.8T | 56.6 |      - |       150.0T |   993573 | 99.4 |    -     |     1000000 |
| /capstor/scratch/cscs/alice        | LUSTRE | 120.3G |  0.1 |      - |       150.0T |     6524 |  0.7 |    -     |     1000000 |
+------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
| /vast/users/cscs/alice             | VAST   |  24.3G | 48.6 |        |        50.0G |   431328 | 86.3 |    -     |      500000 |
| /ritom/scratch/cscs/alice          | VAST   |   3.6T |  1.3 |        |       272.8T |   423610 |  4.2 |    -     |    10000000 |
+------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
```

* `quota` reads a central database, not the file systems of the cluster.
  It prints the same table on every cluster, with the paths of the user on all of Alps, including paths that the current cluster does not mount.
  Compare the paths with `findmnt` before saying that a file system is available here.
* `Usage data updated on` is the time of the snapshot, which can be days old.
  Tell the user that time with the numbers.
  For Lustre, `lfs quota` (below) gives the usage now.
* Home is printed as `/vast/users/cscs/$USER`: it is `/users/$USER`.
* `FS` is `LUSTRE` for the rows above the separator line and `VAST` for those below it.
* `Quota` is the capacity and `Files` the number of files and directories (inodes), each with `Used`, `%` of the limit, `Grace` and the limit.
* On Home and Scratch, `Used` is the usage of the user.
  On Store and Datacache, it is the usage of the whole project, by all its members.
* The units are binary: `T` is TiB and `G` is GiB.
  The limit of Ritom Scratch, `272.8T`, is the documented 300 TB.
* `-` as a limit means that no limit is set.
  `-` or an empty `Grace` means that the soft quota is not exceeded; otherwise it is the time left.
* Check `%` of both `Quota` and `Files`.
  The limit on files is often reached first: in the example, the Store of `g152` uses 56.6% of its capacity, but 99.4% of its files.

### When a quota is reached

* Find the row of the path that the write failed on, and say which limit it reached: capacity or files.
* On Home, files are usually used up by Python virtual environments, conda environments, package caches (`~/.cache`) or builds.
  Move them to Scratch, and do not create new ones in Home.
  To find the directories with the most files, count one directory at a time rather than a whole file system:

  ```console
  $ du --inodes --one-file-system --max-depth=1 $HOME | sort -n | tail
  ```

* Many small files are slow on all of these file systems, and slow them down for every user.
  Pack directories that are not in use with `tar` (and unpack with `tar --touch` on Scratch, so that the unpacked files are not cleaned up at once), and Python environments as [SquashFS images](https://docs.cscs.ch/guides/storage/#ref-guides-storage-venv).
* More space on Store or a Datacache is requested by the PI of the project with a ticket to the [CSCS Service Desk](https://jira.cscs.ch/plugins/servlet/desk).
* Do not delete or move the user's files without asking.

### Usage now, on Lustre

`lfs quota` reads the current usage from Lustre.
Run it on the mount point, not on a subdirectory:

```console
$ lfs quota -h -u $USER /capstor/scratch/cscs
$ lfs quota -h -u $USER /iopsstor/scratch/cscs
```

The limit of Scratch is printed as `0k`, with `using default block quota setting`: the default per-user limit applies, which is in the table above and in `quota`.

Store has a Lustre **project** quota on the directory of the project, not a group quota.
Read the project ID of the directory with `lsattr -dp`, then query it:

```console
$ lsattr -dp /capstor/store/cscs/userlab/g152
 4211 -------------------P-- /capstor/store/cscs/userlab/g152
$ lfs quota -h -p 4211 /capstor/store/cscs
```

Do not use `lfs quota -g` for Store: it counts the files that the group owns anywhere on the file system, which is not the quota of the project.
There is no such command for VAST (Home and Ritom): use `quota`.

## Known issues

These are the file system errors that users of Alps report most often, with their usual cause.
Check the cause before acting on it, and tell the user what you found.

**`Disk quota exceeded`, `[Errno 122]`, `EDQUOT`.**
One of the two limits of the file system is reached: capacity or files, and the message does not say which.
Find the row of the path in `quota`, and check `%` of both `Quota` and `Files`.
Directories and symbolic links count as files: count with `du --inodes` or `find . | wc -l`, not `find . -type f`.
On Store the limit is shared by the whole project, and new projects often have a small limit on files.
On Scratch, `expired` in `Grace` means that the soft quota now acts as a hard one.
If the limit on files is reached exactly, delete some files before creating an archive, which is a new file too.

**Errors that hide a full Home.**
Home (the row `/vast/users/cscs/$USER` in `quota`) is small, and many tools write to it by default, so check it when you see:

* JupyterLab: `Spawn failed: Server at ... didn't respond in 300 seconds`;
* VS Code cannot connect, while `ssh` works (it installs `~/.vscode-server`);
* vim: `E138: Can't write viminfo file`, `E509: Cannot create backup file`;
* a job that writes to Scratch fails with `Disk quota exceeded`: a cache or a log goes to Home.

The usual causes are `~/.cache` (pip, Hugging Face), Python and conda environments, old versions in `~/.vscode-server`, and core dumps.
Suggest moving them to Scratch or Store, and setting `PIP_CACHE_DIR`, `UV_CACHE_DIR` or `HF_HOME` to Scratch.
The Home quota is the same for all users and is not increased.

**VS Code: `Unknown system error -122`.**
-122 is `EDQUOT`: the file system of the file, often a project's Store, is over its quota.
The failed save can leave the file empty: tell the user before they close the editor, and recover the file from git, from the Store backup (a ticket) or from `$HOME/.snapshot`.

**Slurm: `Reason=RaisedSignal:53(Real-time_signal_19)`, and no output file.**
Slurm could not create the output or error file of the job, usually because that file system is over quota.
Check with `quota` and with `touch` in the output directory.

**`sbatch: error: cli_filter plugin terminated with error`.**
After a line such as `user "<user>" scratch inode quota exceeded on /capstor/scratch/cscs`, Slurm refused the job because of a quota.
The line names the file system, which might not be `$SCRATCH`: check `$SCRATCH_OLD` too.
Without a quota line, the cause is something else, such as a project without an allocation on the cluster.

**`quota` still shows the usage from before files were deleted.**
`quota` is a snapshot, usually hourly but sometimes days old: give the user the time after `Usage data updated on`.
Limits are enforced on the current usage.
On Lustre, read it with `lfs quota`, as in "Usage now, on Lustre" above.

**Files missing from Scratch, with the directories still there.**
The cleanup deleted them: their access time was older than the retention period (14 days on Iopsstor, 30 days on Capstor and Ritom).
Files in use are deleted too when their access time is not updated:

* files unpacked from archives or installed by conda or pip keep the old time stamps of the originals (use `tar --touch`);
* reads through a read-only mount in a container do not update the access time;
* Python reads `__pycache__/*.pyc`, so the `.py` files of an environment age out.

A Python environment on Scratch that has lost files fails with `Fatal Python error: init_fs_encoding: failed to get the Python codec of the filesystem encoding`, or cannot import standard-library modules: rebuild it, in Store or as a SquashFS image.
Deleted Scratch files cannot be recovered.
Never suggest `touch`, or any other way of updating access times, to keep files: CSCS forbids it and has cancelled jobs that did it.
Suggest moving data to Store instead.

**Hangs, `Permission denied` on the user's own Scratch, `Input/output error`, `Cannot send after transport endpoint shutdown`.**
On `/capstor` or `/iopsstor`, with Home still working, these are problems of the storage system, not of the user's files or code.
So are processes that ignore `kill -9` and jobs stuck in `CG`.
Do not change permissions and do not run more commands on the hanging path, which hang too: point the user to <https://status.cscs.ch>, and to the Service Desk with times, node names, job IDs and paths if no incident is announced.
A login that prints the welcome message but no prompt can be caused by the same problem: the login scripts read Capstor to set `$STORE`, and Ctrl+C usually gives a prompt.

**Permissions on Store.**

* The project directory has the mode `d---------`: access was closed because the project ended or its Store was marked as ended.
  An active project needs a ticket; an ended one keeps its data for three months.
* Files of another member give `Permission denied`: the owner runs `chgrp -R <group> <dir>` and `chmod -R g+rwX <dir>`; if the owner has left, the PI asks the Service Desk.
* Files deleted by mistake: ask the Service Desk to restore them from tape as soon as possible.
  The backup runs daily, so files created and deleted on the same day are not in it.

**`$STORE` contains a `*`, such as `/capstor/store/cscs/*/g152`.**
The primary group (`id -gn`) has no Store.
Use the Store of another of the user's projects (`id -Gn`), or the PI requests one.

**`Could not chdir to home directory /users/<user>: No such file or directory`.**
A new account's Home and Scratch are created up to an hour or more after the invitation is accepted.
After a few hours, the user opens a ticket.

## Not covered

Moving data into, out of and within Alps, the `xfer` partition, object storage and long-term storage: read [data transfer](https://docs.cscs.ch/storage/transfer/) and the [storage](https://docs.cscs.ch/storage/) pages of the documentation.

## Updates

This skill is published by CSCS at <https://docs.cscs.ch/agents/>.
When the user asks to install or update the CSCS agent skills, follow the instructions on that page.
