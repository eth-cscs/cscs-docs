---
name: cscs-cluster-probes
description: Look up how a CSCS Alps cluster is configured and what it is doing now (Slurm partitions and their limits, QoS, node hardware and features, file systems, tool versions, idle nodes, who holds the nodes, what the current user can submit to, the priority and fair share of jobs and projects, and recent waiting times). Use when helping a user on a CSCS cluster choose a partition, write a job script, or understand why a job is pending, waits longer than the jobs of another project, or was rejected.
---

# CSCS cluster probes

`scripts/probe.sh`, in the directory that contains this file, reports facts about the cluster that it is run on.
It is read-only, submits no jobs, and takes about a second.
Prefer it to parsing `scontrol`, `sinfo` and `sacctmgr` yourself: it combines them, and states why a limit is what it is.

Always pass `--live --format json` on a cluster, and name the probes that you need.
In the examples, `$SKILL` is the directory that contains this file.

```console
$ $SKILL/scripts/probe.sh --live --format json partitions usage access
```

Run `$SKILL/scripts/probe.sh --list --format json` once for the meaning of every field.

Three probes take the jobs or projects that the question is about:

```console
$ $SKILL/scripts/probe.sh --live --format json --job 1234,1235 --account proj1 jobs fairshare usage
$ $SKILL/scripts/probe.sh --live --format json --days 7 waits
```

* `--job` names the jobs of the `jobs` probe; without it, the pending jobs of the user.
  A job that has left the queue is read from the accounting database.
* `--account` names the projects of the `fairshare` and `waits` probes; without it, those of the user.
  Add the account of every job that is asked about, and of every project that the user compares theirs with.
* `--days` is the period of the `waits` probe, which takes a few seconds.
* Run `fairshare` again with the accounts that `jobs` reports in `queue[].ahead.by_account`, to say why those jobs go first.
* The probes describe the person who runs them: `mine`, `member`, `access` and the defaults are theirs.
  If you answer for someone else, name their jobs and accounts with `--job` and `--account`.

If you are not on a cluster but can connect to one with ssh, copy the `scripts` directory there and run it in the same way.
The probe needs only Python 3.6 and the Slurm commands of the cluster.

## Which probe

| Question | Probe | Look at |
|---|---|---|
| Which partition should a job use, and what are its limits? | `partitions` | `nodes.usable`, `job_nodes.max`, `job_node_minutes.max`, `time` |
| Can this user submit to a partition, and with which account and QoS? | `access` | `partitions[].can_submit`, `reason`, `accounts`, `qos` |
| Why was a job rejected at submission? | `access`, `partitions` | `reason`; `job_nodes.max`, `job_node_minutes.max` and `time.max` against the request; `qos.<name>.deny_on_limit` |
| Why is a job pending? | `jobs`, `usage` | `jobs[].project_stopped` and `account_qos` first; then `reason`, `reason_means`, `queue[].ahead`; `qos_nodes` of the partition |
| Why does my job wait while the jobs of another project run? | `jobs`, `fairshare` with both accounts | `queue[].priority`; `usage_to_share` and `fairshare_factor` of each account; `partitions` of the other account |
| Is one user or project holding the partition? | `usage` | `running.largest_user_nodes`, `running.by_account`, against `qos_nodes.limit` |
| Is it normal to wait this long? | `waits`, `fairshare` | `median` and `over_24h` of the partition, of the account, and `longest_waits` |
| Can the user get one job ahead of the others of their project? | `jobs` | `queue[].ahead.same_account`, `queue[].priority.nice`, `priority.age_points_per_day` |
| Will a job start soon? | `jobs`, `usage` | `estimated_start`, `queue[].ahead`; `nodes.idle`, `qos_nodes.free` |
| Why did a job that is gone wait so long? | `jobs`, `waits`, `fairshare` | `waited_hours`, `last_reason`; `longest_waits` for a project that was working off a backlog |
| What hardware does a partition have, and which `--constraint` values exist? | `nodetypes` | `type`, `cpus`, `memory_gb`, `gres`, `features` |
| How many nodes of each type, and with how much memory, does the cluster have? | `nodes` | `type`, `installed_memory_gb`, `nodes`, `memory_gb` |
| Where should data go? | `filesystems` | `path`, `filesystem`, `storage` |
| Which version of Slurm, uenv or the container engine is installed? | `versions` | `tools[].version` |

## Reading the output

* `null` means no limit or not set, never zero.
* `partitions[].nodes.pool` is the number of nodes that a partition is configured on.
  Partitions share nodes, so it is not what the jobs of the partition can use: that is `nodes.usable`, and `nodes.limited_by` names the QoS limit that sets it.
* `partitions[].job_nodes.max` is the largest job that can run in the partition: the tightest of the partition `MaxNodes`, and the per-job (`MaxTRES`) and group (`GrpTRES`) node limits of its QoS.
  A job larger than that is rejected at submission only if the QoS that sets the limit has `deny_on_limit`; otherwise it is accepted and stays pending without end, for example with reason `QOSGrpNodeLimit`.
  The QoS that a job requests can lower the limit further: compare `qos.<name>.max_nodes_per_job`.
  `job_nodes.size_max` is the limit on job size alone, without the group limits; it is what the documentation tables show as *Max nodes/job*, next to the group limit as *Max nodes in use*.
* `partitions[].job_node_minutes.max` limits nodes times the time limit of one job (e.g. 90: 1 node for 90 minutes, or 2 nodes for 45).
* A partition has two kinds of QoS.
  `partition_qos` applies to every job in the partition and is not requested.
  `allowed_qos` lists the ones that a job can request with `--qos`; the limits of each are under `qos`.
* A pending job with reason `QOSGrpNodeLimit` is waiting for a QoS node limit, not for idle nodes.
  Compare `usage` `qos_nodes.in_use` with `limit`.
* `access` checks accounts, groups and QoS.
  It does not check whether the project has budget left.
* `usage`, `jobs` and `fairshare` are snapshots.
  Run them again rather than reusing an earlier answer.
* On a cluster that hides the jobs of other users, `jobs` reports those in `not_found`, and `waits` and `running.by_account` cover only what the user can see.

## Why a job waits

First look at `jobs[].project_stopped`.
If it is true, the project of the job is stopped: its account now has only a QoS, `stop`, that lets no job run.
The job will not start, and nothing else about it matters: do not explain its reason, its priority or the queue.

* Slurm shows such a job with reason `MaxJobsPerAccount`, `QOSMaxJobsPerUserLimit` or `InvalidQOS`, which read as if the job only had to wait for another to end, or was submitted wrongly.
  The job can still show the QoS that it was submitted with, such as `normal`: it is the QoS of the account (`account_qos`) that counts.
* Tell the user that the project cannot run jobs at the moment, and to find out why: they can check the budget and the dates of the project at <https://portal.cscs.ch>, or ask the PI of the project.
  The usual causes are a budget that is used up or a project that has ended, but the probes do not say which: do not guess.
* Do not suggest submitting the jobs again, changing their QoS, or running the work with the account of another project.
  None of it helps while the project is stopped, and what to do depends on the reason.
* The jobs stay in the queue.
  Whether to cancel them is for the user and the PI to decide once the reason is known.

Then compare `jobs[].qos` with `account_qos`.
If the QoS of the job is not one that its account has now, `reason_means` says so: the QoS of the project was changed after the job was submitted, and the job will not start as it is.
The project may have been stopped and started again, or given a QoS of reduced priority with which it can only use some partitions (`account_partitions`).
Explain what you see, and tell the user to check the project at <https://portal.cscs.ch>, or ask the PI, to find out what was changed and why before they submit anything again.

Otherwise, a pending job is in one of two groups, and `jobs[].reason_means` says which.

* It is not ready: it waits for a dependency, a hold, a start time, or a limit on the number of jobs, or it has a QoS that lets no job run.
  Priority plays no part, and waiting longer does not help.
* It is ready and waits for nodes, with reason `Priority`, `Resources` or `QOSGrpNodeLimit`.
  Slurm gives nodes to these jobs in the order of their priority, and `queue[].ahead` counts the ones that go first.
  Which of the three reasons a job shows says little: do not tell a user that a job with `QOSGrpNodeLimit` waits for a different thing than one with `Priority`.

Between two jobs in the same partition and QoS, only two parts of the priority differ.

* `age` grows while the job is eligible, by `priority.age_points_per_day`, up to `priority.max_age_days`.
* `fairshare` is the same for every job of a project, whoever submits it.
  It is low when the project has used more than its share (`fairshare` probe: `usage_to_share` above 1), and rises again as other projects catch up or usage is reset (`priority.usage_reset`).
  A member who has run little waits as long as the one who used the share of the project.

`priority.days_of_waiting_per_fairshare_tenth` compares the two.
Use it to explain an order that looks unfair, in both directions.

* A new job starts before one that has waited for a day, because its project is behind its share.
* Jobs of a project that is far ahead of its share start before the jobs of everyone else, because they have waited for days.
  A project that submits many jobs at once can hold most of a partition in this way for as long as its backlog lasts: check `usage` `running.by_account`, and that project in `waits` `longest_waits`.

The fair-share factors of the projects that run jobs are low and close together, because Slurm ranks them among all users, most of whom have used nothing.
Compare the factors of two projects, and turn the difference into days of waiting; do not call a factor of 0.1 bad by itself.

To judge whether a wait is normal, compare the `waits` of the account with those of the partition, and look at `longest_waits`: one project with a large backlog can account for most of the long waits of a partition, while the others start within minutes.
The probes report the priority and fair share of now, not of the time that a past job waited.

Running jobs are never stopped for a job with a higher priority in the same partition; only partitions with `preempt_mode` other than `OFF` give up nodes, to partitions of a higher `priority_tier`.
So a project can have many jobs running while a job with a higher priority waits: they started before it was submitted, or run in another partition (`fairshare` `partitions`).

When you explain a wait to a user:

* give the numbers: the priority of the job and its parts, how far the project is from its share, how many jobs are ahead;
* say what the user can change: the account that they submit with if they have several (`fairshare` without `--account` compares them), a partition with free nodes or shorter waits (`usage`, `waits`, `access`), a smaller or shorter job, which is more likely to be backfilled;
* suggest `nice` where it fits: see [Letting a job pass with nice](#letting-a-job-pass-with-nice);
* do not name other users.
  The probes name projects, not people, for this reason.
  Which accounts a partition allows (`allowed_accounts`) can be told to a user.
* The share of a project and the limits of a partition are decided by CSCS and the PI of the project.
  If the user thinks that a priority is wrong, they can open a ticket at <https://support.cscs.ch>.
  How shares follow from allocations is described per platform, for example <https://docs.cscs.ch/platforms/mlp/policies/>.
* The documentation for users is <https://docs.cscs.ch/running/slurm/#ref-slurm-priority>: point the user to it for the background.
* Ask the user if they want to have relevant terms for their case explained, e.g. "fair share" and "QoS".

## Letting a job pass with nice

Fair share is per project, so the members of a project cannot raise the priority of a job.
They can lower the priority of their other jobs, so that an urgent one passes them: the nice value of a job is taken off its priority.

```console
$ sbatch --nice=10000 job.sh
$ scontrol update JobId=<jobid> Nice=10000
```

The first is for a new job, the second for one that is already pending.
A user can only do this to their own jobs, and cannot set a negative value, which would raise the priority.
Slurm may also refuse to lower a value that was set: tell the user to choose it with care.

Suggest it only when jobs of the user's own project are in the way: `queue[].ahead.same_account.jobs` is above 0 for the urgent job.

* If those jobs are the user's own, the user can nice them.
* If they are of other members, the user has to ask them: the probes do not say whose they are, and the user knows their colleagues.
* Do not suggest it when the jobs ahead are of other projects: nice on the project's other jobs then changes nothing for the urgent one.
  Never suggest that the user asks people in other projects.

A value is enough when it is larger than the difference in priority between the urgent job and the jobs that should let it pass.
Jobs of one project differ by age only, so `priority.age_points_per_day` times the days by which the other jobs are older, with some margin, is the value to use; 10000 is a reasonable default where that is about a day.
The jobs that are made nice also fall behind the jobs of other projects, so they start later than they would have: say so.
`queue[].priority.nice` shows a value that is already set.

Offer to write out the commands, and a short message for the user to send to the members of their project: the job that is urgent and why, and the `scontrol update` line to run for each of their pending jobs, or `--nice` to add to their submissions for as long as it is needed.
The members can list their pending jobs with `squeue --me --states=PENDING`.

## Intended and live

`--live` reports what the scheduler is using now.
`--intended` reports the configuration that the platform owners deployed, which is what the documentation at <https://docs.cscs.ch> shows.
If the two differ for a partition, the running system was changed temporarily: tell the user what applies now, and that it differs from the documentation.

```console
$ diff <($SKILL/scripts/probe.sh --live partitions) <($SKILL/scripts/probe.sh --intended partitions)
```

Without access to a cluster, read <https://docs.cscs.ch/generated/clusters/index.json> for the list of clusters, then <https://docs.cscs.ch/generated/clusters/CLUSTER/results.json>, with `CLUSTER` replaced by the cluster name.
It is the intended configuration of the published probes, in the same format, from the last time that the documentation was updated.
The `usage`, `access`, `jobs`, `fairshare` and `waits` probes are only available on a cluster.

## Not covered

Quota and how full a file system is, scratch cleanup and backup policies, the remaining budget of a project (the user sees it at <https://portal.cscs.ch>), who held the nodes at a time in the past, and the intended purpose of each partition.
For file systems and quota, use the `cscs-filesystem` skill if it is installed.
For other policies, read the cluster and storage pages of the documentation.

## Updates

This skill is published by CSCS at <https://docs.cscs.ch/agents/>.
When the user asks to install or update the CSCS agent skills, follow the instructions on that page.
