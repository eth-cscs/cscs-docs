[](){#ref-storage-fs}
# File Systems

!!! note
    The different file systems provided on the Alps platforms and policies like quotas and backups are documented here.
    The file systems available on a [cluster][ref-alps-clusters] and policy details are determined by the [cluster][ref-alps-clusters]'s [platform][ref-alps-platforms].
    Please read the documentation for the clusters that you are working on after reviewing this documentation.

<div class="grid cards" markdown>

-   :fontawesome-solid-hard-drive: __File Systems__

    There are three *types* of file system that are provided on Alps clusters:

    |                               |    [backups][ref-storage-backups]  |  [snapshot][ref-storage-snapshots]  |   [cleanup][ref-storage-cleanup]   |    access |
    | ---------                     | ---------- | ---------- | ----------- | --------- |
    | [Home][ref-storage-home]      |    yes     |  yes       |    no       |   user    |
    | [Scratch][ref-storage-scratch]|    no      |  no        |    yes      |   user    |
    | [Store][ref-storage-store]    |    yes     |  no        |    no       |   project |

</div>

<div class="grid cards" markdown>

-   :fontawesome-solid-floppy-disk: __Backups__

    There are two forms of data [backup][ref-storage-backup] that are provided on some file systems.

    :octicons-arrow-right-24: [Backups][ref-storage-backups]

    :octicons-arrow-right-24: [Snapshots][ref-storage-snapshots]

-   :fontawesome-solid-broom: __Cleanup__

    Data retention policies and automatic cleanup of Scratch.

    :octicons-arrow-right-24: [Cleanup policies][ref-storage-cleanup]

-   :fontawesome-solid-layer-group: __Quota__

    Find out about quota on capacity and file counts, and how to check your quota limits.

    :octicons-arrow-right-24: [Quota][ref-storage-quota]

-   :fontawesome-solid-circle-question: __Troubleshooting__

    Error messages and their causes, such as `Disk quota exceeded` and files missing from Scratch.

    :octicons-arrow-right-24: [Known issues][ref-storage-troubleshooting]

</div>

[](){#ref-storage-home}
## Home

The Home file system is mounted on every cluster, and is referenced by the environment variable `$HOME`.
It is a relatively small storage for files such as source code or shell scripts and configuration files, provided on the [Vadret][ref-alps-vadret] file system.

!!! example "Home on Daint"
    The Home path for the user `$USER` is mounted at `/users/$USER`.
    For example, the user `bcumming` on [Daint][ref-cluster-daint]:
    ```console
    $ ssh daint.alps.cscs.ch
    $ echo $HOME
    /users/bcumming
    ```

### Cleanup and expiration

There is no [cleanup policy][ref-storage-cleanup] on Home, and the contents are retained for three months after your last project finishes.

### Quota

All users get a [quota][ref-storage-quota] of 50 GB and 500,000 inodes in Home.

### Backups

Daily [snapshots][ref-storage-snapshots] for the last seven days are provided in the hidden directory `$HOME/.snapshot`.

!!! under-construction "Backup is not yet available on Home"
    [Backups][ref-storage-backups] to tape storage are currently being implemented for Home directories.

[](){#ref-storage-scratch}
## Scratch

The Scratch file system is a fast workspace tuned for use by parallel jobs, with an emphasis on performance over reliability, hosted on the [Capstor][ref-alps-capstor] Lustre filesystem or the [Ritom][ref-alps-ritom] VAST NFS filesystem.
See the [Lustre guide][ref-guides-storage-lustre] and [VAST guide][ref-guides-storage-vast-ritom] for some hints on how to get the best performance out of each filesystem.

All users on Alps get their own Scratch path.
On the [HPC Platform][ref-platform-hpcp] clusters Eiger, Daint it points to `/ritom/scratch/cscs/$USER`, on the [Climate and Weather Platform][ref-platform-cwp] cluster Santis it points to `/capstor/scratch/cscs/$USER`.

!!! info "`$SCRATCH` on MLP points to Iopsstor"
    On the machine learning platform (MLP) systems [clariden][ref-cluster-clariden] and [bristen][ref-cluster-bristen] the `$SCRATCH` variable points to storage on [Iopsstor][ref-alps-iopsstor].
    See the [MLP docs][ref-mlp-storage] for more information.

### Cleanup and expiration

The [cleanup policy][ref-storage-cleanup] is enforced on Scratch, to ensure continued performance of the file system.

A daily process removes files that have not been **accessed (either read or written)** within the retention period:

* **30 days** on [Capstor][ref-alps-capstor] (`/capstor/scratch/cscs/$USER`)
* **30 days** on [Ritom][ref-alps-capstor] (`/ritom/scratch/cscs/$USER`)
* **14 days** on [Iopsstor][ref-alps-iopsstor] (`/iopsstor/scratch/cscs/$USER`)

Furthermore, when capacity grows above:

* 60%: users are asked to start removing or archiving unneeded files
* 80%: CSCS will start removing files and paths without further notice.

!!! warning "Hidden directories are excluded from the cleaning policy"
    The following directories are automatically created by the system and are **not** subject to the cleaning policy. They will never be automatically deleted:

    - `.uenv-images`: used by [uenv][ref-uenv] as the default repository for [managing uenv images][ref-uenv-manage].

    Using this directory to store general data in order to circumvent the cleaning policy is a violation of CSCS usage policies.

    This directory can consume significant disk space and inodes over time.
    If you no longer need the environments stored there, you can safely remove them manually to free up space.

    Note that the following directories **are** subject to the cleaning policy and their contents will be removed if not accessed within the retention period:

    - `.enroot`: container images downloaded by the user
    - `.edf_imagestore`: container images used by the [Container Engine][ref-container-engine]

### Quota

A [soft quota][ref-storage-quota-types] is enforced on the Scratch file system, with a grace period to allow data transfer.

The [quota][ref-storage-quota] limits on each Scratch file system are:

| Scratch file system | disk space | inodes |
| -- | -- | -- |
| [Capstor][ref-alps-capstor] (`/capstor/scratch`) | 150 TB | 1 million |
| [Ritom][ref-alps-ritom] (`/ritom/scratch`) | 300 TB | 10 million |
| [Iopsstor][ref-alps-iopsstor] (`/iopsstor/scratch`) | 50 TB | 50 million |

Which of these file systems is available depends on the platform and cluster.
Use the command [`quota`][ref-storage-quota-cli] to see the limits and usage for the paths that you have access to.

The soft quota grace period is two weeks.

!!! important
    In order to prevent a degradation of the file system performance, please check your disk space and inode usage with the command [`quota`][ref-storage-quota-cli].
    Even if you are not close to the quota, please endeavor to reduce usage wherever possible to improve user experience for everybody on the system.

### Backups

There are no backups on Scratch.
Please ensure that you move important data to a file system with backups, for example [Store][ref-storage-store].

[](){#ref-storage-store}
## Store

Store is a large, medium-performance, storage on the [Capstor][ref-alps-capstor] Lustre file system for sharing data within a project, and for medium term data storage.
See the [Lustre guide][ref-guides-storage-lustre] for some hints on how to get the best performance out of the filesystem.

Space on Store is allocated per-project, with a path created for each project.
To accomodate the different customers and projects on Alps, the project paths are organised as follows:

```
/capstor/store/<tenant>/<customer>/<group_id>
```

* **`tenant`**: there are currently two tenants, `cscs` and `mch`:
    * the vast majority of projects are hosted by the `cscs` tenant.
* **`customer`**: refers to the contractual partner responsible for the project.
   Examples of customers include:
    * `userlab`: projects allocated in the CSCS User Lab through open calls. The majority of projects are hosted here, particularly on the [HPC platform][ref-platform-hpcp].
    * `swissai`: most projects allocated on the [Machine Learning Platform][ref-platform-mlp].
    * `2go`: projects allocated under the [CSCS2GO](https://2go.cscs.ch) scheme.
* **`group_id`**: refers to the linux group created for the project.

??? example "Which groups and projects am I a member of?"
    Users often are part of multiple projects, and by extension their associated `groupd_id` groups.
    You can get a list of your groups using the `id` command in the terminal:
    ```console
    $ id $USER
    uid=12345(bobsmith) gid=32819(g152) groups=32819(g152),33119(g174),32336(vasp6)
    ```
    Here the user `bobsmith` is in three projects (`g152`, `g174` and `vasp6`), with the project `g152` being their **primary project**. 
    In the terminal, use the following command to find your **primary group**:
    ```console
    $ id -gn $USER
    g152
    ```

!!! info "The `$STORE` environment variable"
    On some clusters, for example, [Eiger][ref-cluster-eiger] and [Daint][ref-cluster-daint], the project folder for your primary project can be accessed using the `$STORE` environment variable.

!!! warning "Avoid using Store for jobs"
    Store is tuned for storing results and shared datasets, specifically it has fewer meta data servers assigned to it.

    Use the Scratch file systems, which are tuned for fast parallel I/O, for storing input and output for jobs.

### Cleanup and expiration

There is no [cleanup policy][ref-storage-cleanup] on Store, and the contents are retained for three months after the project ends.

### Quota

Paths on Store is allocated per-project: a path is created for each project with a [quota][ref-storage-quota] based on the initial resource request.
Users have read and write access to the Store paths for each project that they are a member of, and you can check the quota on Store for all of your projects using the [`quota`][ref-storage-quota-cli] tool.

### Backups

[Backups][ref-storage-backups] are performed on Store, with the three most recent copies of every file backed up to tape every 24 hours.

[](){#ref-storage-quota}
## Quota

Storage quota is a limit on available storage applied to:

* **capacity**: the total size of files;
* and **inodes**: the total number of files and directories.

??? note "What is an inode?"
    inodes are data structures that describe Linux file system objects like files and directories - every file and directory has a corresponding inode.

    Large inode counts degrade file system performance in multiple ways.
    For example, Lustre file systems have separate metadata and data management.
    Excessive inode usage can overwhelm the metadata services, causing degradation across the file system.

!!! tip "Consider compressing paths to reduce inode usage"
    Consider archiving folders that you are not actively using with the tar command to reduce used capacity and the number of inodes.

    Consider compressing directories full of many small input files as SquashFS images (see the following example of generating [SquashFS images][ref-guides-storage-venv] for an example) - which pack many files into a single file that can be mounted to access the contents efficiently.

!!! tip "Update file timestamps when unpacking tar files"
    The default behavior of the `tar` command is to retain the access date of the original file when unpacking tar balls.
    When unpacking on a file system with [cleanup policy][ref-storage-cleanup], use the `--touch` flag with `tar` to ensure that the files won't be cleaned up prematurely.
    For example:
    ```console
    $ tar --touch -xvf data_archive.tgz
    ```

There are two types of quota:

[](){#ref-storage-quota-types}

* **Soft quota** when exceeded there is a grace period for transferring or deleting files, before it will become a hard quota.
* **Hard quota** when exceeded no more files can be written.


[](){#ref-storage-quota-cli}
### Checking quota

You can check your storage quotas with the command `quota` on the front-end system Ela (`ela.cscs.ch`) and the login nodes of [Daint][ref-cluster-daint], [Santis][ref-cluster-santis], [Clariden][ref-cluster-clariden] and [Eiger][ref-cluster-eiger].

!!! agents "Let a coding agent check your quota"
    The [`cscs-filesystem` agent skill][ref-agents-skills] tells an agent which file systems a cluster mounts, what each path is for, and how to read the output of `quota`.

The tool prints one row for each path that you have access to on Alps, with the capacity used and the number of files used, the limit of each, and the grace period left if a [soft quota][ref-storage-quota-types] is exceeded.
If you are in multiple projects, the [Store][ref-storage-store] path of each project that you are a member of is shown.

??? example "Checking your quota on Eiger"
    ```console
    $ ssh eiger.alps.cscs.ch
    $ quota
    Retrieving data ...

    User: user
    Usage data updated on: 2026-12-03 10:34:11
    +------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
    |                                             |                 Quota                 |                  Files                   |
    +------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
    | Directory                          | FS     |   Used |    % |  Grace | Quota limit  |     Used |    % |   Grace  | Files limit |
    +------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
    | /iopsstor/scratch/cscs/user        | LUSTRE |  49.8G |  0.1 |      - |        50.0T |      513 |  0.0 |    -     |    50000000 |
    | /capstor/store/cscs/mch/s83c       | LUSTRE |   1.7T |  1.1 |      - |       150.0T |   490926 | 49.1 |    -     |     1000000 |
    | /capstor/store/cscs/director2/g33  | LUSTRE |  84.8T | 56.6 |      - |       150.0T |   993573 | 99.4 |    -     |     1000000 |
    | /capstor/store/cscs/director2/g174 | LUSTRE |   9.6T |  6.4 |      - |       150.0T |   535490 | 53.5 |    -     |     1000000 |
    | /capstor/store/cscs/cscs/public    | LUSTRE | 653.8G |  6.4 |      - |        10.0T |   657533 | 65.8 |    -     |     1000000 |
    | /capstor/scratch/cscs/user         | LUSTRE | 120.3G |  0.1 |      - |       150.0T |     6524 |  0.7 |    -     |     1000000 |
    | /capstor/archive/cscs/mch/s83c     | LUSTRE |   4.0K |  0.0 |      - |       150.0T |        1 |  0.0 |    -     |     1000000 |
    +------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
    | /vast/users/cscs/user              | VAST   |  24.3G | 48.6 |        |        50.0G |   431328 | 86.3 |    -     |      500000 |
    | /ritom/scratch/cscs/user           | VAST   |   3.6T |  1.3 |        |       272.8T |   423610 |  4.2 |    -     |    10000000 |
    +------------------------------------+--------+--------+------+--------+--------------+----------+------+----------+-------------+
    ```

    * The usage data is a snapshot taken at the time printed in `Usage data updated on`, and can be several days old.
    * The data is read from the storage systems, not from the cluster where `quota` runs, so every cluster prints the same table, which can include paths that are not mounted on that cluster.
      For example, `/ritom/scratch` is listed on Santis, which does not mount it.
    * The paths are those of the storage systems, which can differ from the mount points on the clusters: `/vast/users/cscs/user` is mounted at `/users/user` (i.e. `$HOME`).
    * For Scratch and Home, `Used` is your own usage.
      For Store, it is the usage of the whole project, by all of its members: here the user is in the projects `s83c`, `g33` and `g174`.
    * The units are binary: `T` is TiB and `G` is GiB, so the limit of `272.8T` on Ritom scratch is 300 TB.
    * Check both the capacity and the number of files: here the Store path of `g33` uses 56.6% of its capacity, but 99.4% of its files.

[](){#ref-storage-backup}
## Backup

There are two methods for retaining backup copies of data on CSCS file systems, namely [backups][ref-storage-backups] and [snapshots][ref-storage-backups].

[](){#ref-storage-backups}
### Backups

Backups store copies of files on slow, high-capacity, tape storage.
The backup process checks for modified or new files every 24 hours, and makes a copy on tape of every new or modified file.

* up to three copies of a file are stored (the three most recent copies).

!!! question "How do I restore from a backup?"
    Open a [service desk](https://jira.cscs.ch/plugins/servlet/desk/site/global) ticket with *request type* "Storage and File systems" to restore a file or directory.

    Please provide the following information in the request:

    * the **full path** to restore, e.g.:
        * a file: `/capstor/store/cscs/your_project/software/data/results.tar.gz`
        * or a directory: `/capstor/store/cscs/your_project/software/data`.
    * the **date** to restore from:
        * the most recent backup older than the date will be used.

[](){#ref-storage-snapshots}
### Snapshots

A snapshot is a full copy of a file system at a certain point in time, that can be accessed via a special hidden directory.

!!! note "Where are snapshots available?"
    Currently, only the [Home][ref-storage-home] file system provides snapshots, with snapshots of the last 7 days available in the path `$HOME/.snapshot`.

??? example "Accessing snapshots on Home"
    The snapshots for [Home][ref-storage-home] are in the hidden `.snapshot` path in Home (the path is not visible even to `ls -a`)
    ```console
    $ ls $HOME/.snapshot
    big_catalog_2025-05-21_08_49_34_UTC
    big_catalog_2025-05-21_09_19_34_UTC
    users_2025-05-14_22_59_00_UTC
    users_2025-05-15_22_59_00_UTC
    users_2025-05-16_22_59_00_UTC
    users_2025-05-17_22_59_00_UTC
    users_2025-05-18_22_59_00_UTC
    users_2025-05-19_22_59_00_UTC
    users_2025-05-20_22_59_00_UTC
    ```

[](){#ref-storage-cleanup}
## Cleanup policies

The performance of Lustre file systems is affected by file system occupancy and the number of files.
Ideally occupancy should not exceed 60%, with severe performance degradation for all users when occupancy exceeds 80% and when there are too many small files.

File cleanup removes files that are not being used to ensure that occupancy and file counts do not affect file system performance.

A daily process removes files that have not been **accessed (either read or written)** within the retention period:

* **30 days** on [Capstor][ref-alps-capstor] (`/capstor/scratch/cscs/$USER`)
* **30 days** on [Ritom][ref-alps-capstor] (`/ritom/scratch/cscs/$USER`)
* **14 days** on [Iopsstor][ref-alps-iopsstor] (`/iopsstor/scratch/cscs/$USER`)

??? example "How can I tell when a file was last accessed?"
    The access time of a file can be found using the `stat` command.
    For example, to get the access time of the file `./src/affinity.h`:

    ```console
    $ stat -c %x ./src/affinity.h
    2025-05-23 16:27:40.580767016 +0200
    ```

!!! warning "Do not artificially update the access time of files"
    It is not allowed to automatically or artificially update the access time of files to avoid the cleanup policy, and CSCS scans for these activities.

    Please move data to a file system that is suitable for persistent storage instead.

In addition to the automatic deletion of old files, if occupancy exceeds 60% the following steps are taken to maintain performance of the file system:

* **Occupancy ≥ 60%**: CSCS will ask users to take immediate action to remove unnecessary data.
* **Occupancy ≥ 80%**: CSCS will start manually removing files and folders without further notice.

!!! info "How do I ensure that important data is not cleaned up?"
    File systems with cleanup, namely [Scratch][ref-storage-scratch], are not intended for long term storage.
    Copy the data to a file system designed for file storage that does not have a cleanup policy, for example [Store][ref-storage-store].

[](){#ref-storage-troubleshooting}
## Known issues

??? warning "`Disk quota exceeded`"
    Messages like `mkdir: cannot create directory 'test': Disk quota exceeded` or `OSError: [Errno 122] Disk quota exceeded` mean that one of the two [quotas][ref-storage-quota] of the file system has been reached: capacity, or the number of files (inodes).
    The message does not say which one, and the limit on the number of files is often reached first.
    Run [`quota`][ref-storage-quota-cli], find the row of the path that the write failed on, and check the `%` of both `Quota` and `Files`.

    * Directories and symbolic links count as files.
      Count them all with `du --inodes` or `find . | wc -l`, not with `find . -type f`.
    * On [Store][ref-storage-store], the quota is shared by all members of the project, and new projects often have a small limit on the number of files.
    * On [Scratch][ref-storage-scratch], the [soft quota][ref-storage-quota-types] becomes a hard quota when the two-week grace period ends: `quota` then shows `expired` in the `Grace` column.

    Delete the files that you no longer need, then pack directories of small files that are not in use with `tar`, or as [SquashFS images][ref-guides-storage-venv].
    If the limit on files has been reached exactly, delete some files before creating the archive, which is a new file too.
    The PI of a project can ask the [Service Desk](https://support.cscs.ch) for more capacity or files on Store, with a justification.

??? warning "Home is full: JupyterLab, VS Code or vim fail"
    Many tools write to [Home][ref-storage-home] by default, so a full Home often shows up as another error:

    * JupyterLab does not start: `Spawn failed: Server at ... didn't respond in 300 seconds`;
    * VS Code cannot connect to a cluster, although `ssh` to the same cluster works, because it cannot install its server in `~/.vscode-server`;
    * vim prints `E138: Can't write viminfo file` or `E509: Cannot create backup file`;
    * a batch job that writes its output to Scratch fails with `Disk quota exceeded`, because a cache or a log is written to Home.

    In the output of `quota`, Home is the row `/vast/users/cscs/$USER`.
    Its limits are 50 GB and 500,000 files, the same for all users.
    The usual causes are caches (`~/.cache`, for example of pip and Hugging Face), Python and conda environments, old versions of the VS Code server, and core dumps.

    ```console title="Find the directories in Home with the most files"
    $ du --inodes --one-file-system --max-depth=1 $HOME | sort -n | tail
    ```

    Replace `--inodes` with `-h`, and `sort -n` with `sort -h`, to find the largest directories instead.
    Move environments and data to [Scratch][ref-storage-scratch] or [Store][ref-storage-store], and point caches to Scratch, for example with the variables `PIP_CACHE_DIR`, `UV_CACHE_DIR` and `HF_HOME`.

??? warning "VS Code: `Unknown system error -122`"
    A message such as `Failed to save '<file>': Unable to write file ... Unknown system error -122` means `Disk quota exceeded`: the file system that the file is on, often the [Store][ref-storage-store] of a project, has reached its quota.
    The file can be left empty by the failed save.
    Recover its contents from version control, from the [backup][ref-storage-backups] of Store or the [snapshots][ref-storage-snapshots] of Home, then free space and save again.

??? warning "Slurm job fails with `RaisedSignal:53` and writes no output"
    A job that fails with `JobState=FAILED Reason=RaisedSignal:53(Real-time_signal_19)`, and leaves no output file, could not create its output or error file.
    The usual cause is that the file system of the output path has reached its quota.
    Check with `quota`, and try `touch` in the output directory.

??? warning "`sbatch: error: cli_filter plugin terminated with error`"
    Slurm checks the quotas of the user when a job is submitted, and refuses the job if one is exceeded, for example:

    ```console
    $ sbatch job.sh
    user "<user>" scratch inode quota exceeded on /capstor/scratch/cscs
    sbatch: error: cli_filter plugin terminated with error
    ```

    The message names the file system, which might not be the one that `$SCRATCH` points to.
    Delete or pack files on that file system to go below the quota.

    Without a message about a quota, this error has another cause, such as a project without an allocation on the cluster.

??? warning "`quota` still shows the old usage after deleting files"
    `quota` prints a snapshot of the usage, taken at the time shown after `Usage data updated on`.
    The snapshot is usually updated every hour, but can be several days old.
    The limits are enforced on the current usage, not on the snapshot.

    On Lustre ([Capstor][ref-alps-capstor] and [Iopsstor][ref-alps-iopsstor]), `lfs quota` prints the current usage of Scratch.
    Run it on the mount point:

    ```console title="Current usage of Scratch on Capstor"
    $ lfs quota -h -u $USER /capstor/scratch/cscs
    ```

    The limit is printed as `0k` with `using default block quota setting`: the default limit applies, which is the one shown by `quota`.

??? warning "Files deleted from Scratch although they were in use"
    The [cleanup][ref-storage-cleanup] deletes files whose last access is older than the retention period, and leaves the directories in place.
    Some ways of using files do not update their access time, so files that are in use can be deleted:

    * Files unpacked from an archive, or installed by `conda`, `pip` and similar tools, can keep the time stamps of the original files, which can be years old.
      They can then be deleted within a day.
      Use `tar --touch` when unpacking, as described in [Quota][ref-storage-quota].
    * Reading a file through a read-only mount in a container does not update its access time.
    * Python reads the compiled `.pyc` files in `__pycache__`, not the `.py` files beside them, so the source files of a Python environment are deleted although the environment is used every day.

    A Python environment on Scratch that has lost files fails with errors such as `Fatal Python error: init_fs_encoding: failed to get the Python codec of the filesystem encoding`, or cannot import a module of the standard library.

    Files deleted from Scratch cannot be recovered: there are no backups or snapshots.
    Do not update access times to keep files: this is [not allowed][ref-storage-cleanup].
    Keep software, Python environments and data that must be kept in [Store][ref-storage-store], or pack them as [SquashFS images][ref-guides-storage-venv], and copy the results of jobs to Store when they finish.

??? warning "`ls` hangs, or `Permission denied` on your own Scratch"
    Commands such as `ls`, `cd`, `du` and `rsync` that hang on `/capstor` or `/iopsstor`, while Home works, are caused by a problem of the storage system.
    So is `Permission denied` on directories that you own, such as `ls: cannot open directory '/capstor/scratch/cscs/<user>': Permission denied`.
    Other signs are processes that ignore `kill -9`, jobs that stay in the `CG` (completing) state, and the errors `Cannot send after transport endpoint shutdown` and `Input/output error`.

    Check [status.cscs.ch](https://status.cscs.ch), and do not change the permissions of your files.
    Processes that hang continue when the file system recovers.
    If no incident is announced, contact the [Service Desk](https://support.cscs.ch) with the time, the node names, the job IDs and the paths.

??? warning "Login hangs after the welcome message"
    If `ssh` prints the welcome message but no prompt, the login scripts could be waiting for [Capstor][ref-alps-capstor], which they read to set `$STORE`, during a problem of the storage system.
    Pressing Ctrl+C usually gives a prompt.
    Check [status.cscs.ch](https://status.cscs.ch).

??? warning "`Permission denied` on the Store of a project"
    If `ls -ld` shows the Store path of the project with the permissions `d---------`, access to it has been closed, which happens when the project ends.
    If the project is still active, contact the [Service Desk](https://support.cscs.ch).
    The data of a project that has ended is kept for three months: copy what you need before then.

??? warning "`Permission denied` on files of other members of the project"
    Files in [Store][ref-storage-store] belong to the user who created them, and are only shared if they belong to the group of the project and have group permissions.
    The owner of the files can give access to the project:

    ```console title="Share a directory with the project g152"
    $ chgrp -R g152 <directory>
    $ chmod -R g+rwX <directory>
    ```

    If the owner has left the project, the PI can ask the [Service Desk](https://support.cscs.ch) to change the permissions.
    To check which group new files get, run `id -gn` before creating them.

??? warning "`$STORE` contains a `*`"
    A value such as `/capstor/store/cscs/*/g152` means that your primary project, the group printed by `id -gn`, has no path on Store.
    Use the full path of the Store of another of your projects, or ask the PI to request space on Store for the project.

??? warning "`Could not chdir to home directory /users/<user>: No such file or directory`"
    Home and Scratch are created by an automated process after you accept the invitation to a project, which can take an hour or more.
    If they are still missing after a few hours, contact the [Service Desk](https://support.cscs.ch).

??? warning "Files deleted from Store by mistake"
    Ask the [Service Desk](https://support.cscs.ch) to restore them from the [backup][ref-storage-backups] as soon as possible.
    The backup runs once a day, so a file that was created and deleted on the same day might not be in it.
    Any member of a project can delete its files: to protect data that is finished, remove the write permission of the group with `chmod -R g-w <directory>`.

!!! todo
    Known issue: [writing with specific group access](https://confluence.cscs.ch/spaces/KB/pages/276955350/Writing+on+project+if+you+belong+to+more+than+one+group)


