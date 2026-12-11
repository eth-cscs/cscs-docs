"""Collectors for Slurm: partitions, node types, QoS, and the state of the queue.

Partitions and node types can be read from two sources:

  intended  slurm.conf, the configuration that the platform owners deployed.
            This is what the documentation shows: it does not change when a
            partition or node is modified on the running system with
            `scontrol update`, so regenerating the docs is not affected by
            temporary changes.
  live      `scontrol show partition` and `sinfo`, what the scheduler is using
            at the moment. This is what an agent helping a user on the system
            needs.

QoS limits are stored in the accounting database, not in slurm.conf, so both
sources read them from `sacctmgr show qos`.

The collectors return the facts as Slurm states them. What they mean together
(for example, how many nodes the jobs of a partition can use) is worked out in
probes.py.

Runs on the login nodes, which provide Python 3.6: no f-strings.
"""
import math
import os
import re
import time
from collections import OrderedDict

from system import ProbeError


# -- slurm.conf ---------------------------------------------------------------

def split_top(expr):
    """Split a host list on the commas that are outside brackets."""
    items, depth, start = [], 0, 0
    for i, char in enumerate(expr):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        elif char == "," and depth == 0:
            items.append(expr[start:i])
            start = i + 1
    items.append(expr[start:])
    return [item for item in items if item]


def expand(expr):
    """Expand a Slurm host list, e.g. nid[001-003,007] -> four names."""
    names = []
    for item in split_top(expr):
        match = re.match(r"^([^\[]*)\[([^\]]*)\](.*)$", item)
        if not match:
            names.append(item)
            continue
        head, ranges, tail = match.groups()
        for part in ranges.split(","):
            low, _, high = part.partition("-")
            high = high or low
            for i in range(int(low), int(high) + 1):
                names.extend(expand(head + str(i).zfill(len(low)) + tail))
    return names


def conf_lines(path):
    """Logical lines of slurm.conf: comments removed, continuations joined,
    Include directives followed."""
    pending = ""
    with open(path) as handle:
        for raw in handle:
            line = pending + raw.split("#", 1)[0].rstrip()
            if line.endswith("\\"):
                pending = line[:-1]
                continue
            pending = ""
            line = line.strip()
            if not line:
                continue
            match = re.match(r"(?i)^include\s+(\S+)$", line)
            if match:
                included = os.path.join(os.path.dirname(path), match.group(1))
                for inner in conf_lines(included):
                    yield inner
            else:
                yield line


def fields(line):
    """The key=value pairs of a line, with lower case keys, in order."""
    pairs = re.findall(r"(\w+)\s*=\s*(\"[^\"]*\"|\S*)", line)
    return OrderedDict((key.lower(), value.strip('"')) for key, value in pairs)


def node_cpus(attrs):
    if "cpus" in attrs:
        return attrs["cpus"]
    if "procs" in attrs:
        return attrs["procs"]
    total = 1
    for key in ("boards", "sockets", "corespersocket", "threadspercore"):
        total *= int(attrs.get(key, 1))
    if "sockets" not in attrs and "socketsperboard" in attrs:
        total *= int(attrs["socketsperboard"])
    return str(total)


def name_list(value):
    """A sorted list of names, or None where Slurm applies no restriction (ALL).

    Sorted because the order of a list of QoS, accounts or groups means nothing
    to Slurm: reordering AllowQos in slurm.conf must not change the results."""
    if value is None or value.upper() in ("ALL", "N/A", "(NULL)", ""):
        return None
    return sorted(name for name in value.split(",") if name)


def partition(attrs, nodes, nodetypes):
    """One partition, from the fields of a slurm.conf line or of
    `scontrol show partition`, which use the same names."""
    def yes(key):
        return attrs.get(key, "NO").upper() == "YES"

    def upper(key):
        return attrs[key].upper() if attrs.get(key) else None

    qos = attrs.get("qos", "")
    return {
        "name": attrs["partitionname"],
        "default": yes("default"),
        "hidden": yes("hidden"),
        "nodes": nodes,
        "maxnodes": attrs.get("maxnodes", "UNLIMITED"),
        "defaulttime": attrs.get("defaulttime", "NONE"),
        "maxtime": attrs.get("maxtime", "UNLIMITED"),
        "allowqos": name_list(attrs.get("allowqos")),
        "qos": None if qos in ("", "N/A") else qos,
        "priority": int(attrs.get("prioritytier", 1)),
        "allowaccounts": name_list(attrs.get("allowaccounts")),
        "allowgroups": name_list(attrs.get("allowgroups")),
        "preemptmode": upper("preemptmode"),
        "oversubscribe": upper("oversubscribe") or upper("shared"),
        "nodetypes": nodetypes,
    }


def node_sockets(attrs):
    if "sockets" in attrs:
        return int(attrs["sockets"])
    return int(attrs.get("boards", 1)) * int(attrs.get("socketsperboard", 1))


def gpu_count(gres):
    """GPUs in a Gres value such as gpu:4, gpu:a100:4 or gpu:4(S:0-3)."""
    total = 0
    for item in split_top(re.sub(r"\([^)]*\)", "", gres or "")):
        parts = item.split(":")
        if parts[0] == "gpu" and len(parts) > 1 and parts[-1].isdigit():
            total += int(parts[-1])
    return total


def node_entry(name, attrs):
    """One node, from the fields of a slurm.conf line or of
    `scontrol show node`, which use the same names."""
    gres = attrs.get("gres", "")
    return {
        "name": name,
        "sockets": node_sockets(attrs),
        "cores_per_socket": int(attrs.get("corespersocket", 1)),
        "memory_mib": int(attrs.get("realmemory", 1)),
        "gres": "" if gres == "(null)" else gres,
        # The partitions that the node is in. slurm.conf names them on the
        # partition lines instead: see load_conf_nodes.
        "partitions": [name for name in attrs.get("partitions", "").split(",")
                       if name and name != "(null)"],
    }


def read_conf(path):
    """The nodes, node sets and partition lines of slurm.conf, with the
    DEFAULT lines applied."""
    nodes = OrderedDict()       # name -> attributes
    nodesets = {}               # name -> fields
    partition_lines = []
    node_default, partition_default = {}, {}

    for line in conf_lines(path):
        attrs = fields(line)
        if not attrs:
            continue
        kind = next(iter(attrs))
        if kind == "nodename":
            if attrs["nodename"].upper() == "DEFAULT":
                node_default.update(attrs)
                continue
            merged = dict(node_default)
            merged.update(attrs)
            for name in expand(attrs["nodename"]):
                nodes[name] = merged
        elif kind == "nodeset":
            nodesets[attrs["nodeset"]] = attrs
        elif kind == "partitionname":
            if attrs["partitionname"].upper() == "DEFAULT":
                partition_default.update(attrs)
                continue
            merged = dict(partition_default)
            merged.update(attrs)
            partition_lines.append(merged)
    return nodes, nodesets, partition_lines


def features(attrs):
    return attrs.get("feature", attrs.get("features", ""))


def resolve(expr, nodes, nodesets):
    """The names of the nodes of a Nodes= expression of slurm.conf: node
    names and ranges, node sets, and ALL."""
    members = OrderedDict()
    for item in split_top(expr):
        if item.upper() == "ALL":
            found = list(nodes)
        elif item in nodesets:
            nodeset = nodesets[item]
            if "nodes" in nodeset:
                found = resolve(nodeset["nodes"], nodes, nodesets)
            else:
                wanted = nodeset.get("feature", "")
                found = [n for n, a in nodes.items() if wanted in features(a).split(",")]
        else:
            found = expand(item)
        for name in found:
            members[name] = True
    return list(members)


def load_conf_nodes(path):
    """Every node that slurm.conf defines, whether or not it is in a partition."""
    nodes, nodesets, partition_lines = read_conf(path)
    entries = OrderedDict((name, node_entry(name, attrs)) for name, attrs in nodes.items())
    for attrs in partition_lines:
        for member in resolve(attrs.get("nodes", ""), nodes, nodesets):
            if member in entries:
                entries[member]["partitions"].append(attrs["partitionname"])
    return list(entries.values())


def load_conf(path):
    """Partitions and their node types as slurm.conf defines them."""
    nodes, nodesets, partition_lines = read_conf(path)

    partitions = []
    for attrs in partition_lines:
        members = resolve(attrs.get("nodes", ""), nodes, nodesets)
        nodetypes = OrderedDict()
        for member in members:
            if member not in nodes:
                raise ProbeError("partition %s uses node %s, which has no NodeName definition"
                                 % (attrs["partitionname"], member))
            node = nodes[member]
            key = (node_cpus(node), node.get("realmemory", "1"),
                   node.get("gres", ""), features(node), node.get("corespersocket", "1"))
            nodetypes[key] = nodetypes.get(key, 0) + 1
        partitions.append(partition(attrs, len(members), nodetypes))
    # Where more than one partition sets Default=YES, slurmctld uses the last.
    defaults = [p for p in partitions if p["default"]]
    for extra in defaults[:-1]:
        extra["default"] = False
    return partitions


# -- the running system -------------------------------------------------------

SCONTROL_PARTITIONS = ["scontrol", "show", "partition", "--oneliner"]

# SINFO_FORMAT is preset site-wide in /etc/profile.d/cscs.sh, so an explicit -o
# is required. Without --exact, sinfo merges nodes whose CPUs or memory differ
# and prints the minimum with a "+" suffix. Features are the available ones
# (%f), not the active ones (%b), which depend on the options a node was last
# booted with. The cores per socket (%Y) identify the Alps node type.
SINFO_NODETYPES = ["sinfo", "--noheader", "--exact", "-o", "%R|%D|%c|%m|%G|%f|%Y"]


def load_live(scontrol, sinfo=""):
    """Partitions as the scheduler reports them, with their node types if the
    output of SINFO_NODETYPES is given."""
    partitions = OrderedDict()
    for line in scontrol.splitlines():
        attrs = fields(line)
        if "partitionname" in attrs:
            partitions[attrs["partitionname"]] = partition(
                attrs, int(attrs.get("totalnodes", 0)), OrderedDict())
    for line in sinfo.splitlines():
        line = line.strip()
        if not line:
            continue
        name, count, cpus, memory, gres, features, cores = line.split("|")
        if name not in partitions:
            continue
        gres = "" if gres == "(null)" else re.sub(r"\(S:[^)]*\)", "", gres)
        features = "" if features == "(null)" else features
        nodetypes = partitions[name]["nodetypes"]
        key = (cpus, memory, gres, features, cores)
        nodetypes[key] = nodetypes.get(key, 0) + int(count)
    return list(partitions.values())


SCONTROL_NODES = ["scontrol", "show", "node", "--oneliner"]


def load_live_nodes(text):
    """Every node that the scheduler knows, from the output of SCONTROL_NODES."""
    nodes = []
    for line in text.splitlines():
        attrs = fields(line)
        if "nodename" in attrs:
            nodes.append(node_entry(attrs["nodename"], attrs))
    return nodes


def load_nodes(system, source):
    if source == "intended":
        nodes = load_conf_nodes(system.slurm_conf())
    else:
        nodes = load_live_nodes(system.run("scontrol-nodes", SCONTROL_NODES))
    if not nodes:
        raise ProbeError("no nodes found")
    return nodes


def load_partitions(system, source, nodetypes=False):
    if source == "intended":
        partitions = load_conf(system.slurm_conf())
    else:
        sinfo = system.run("sinfo-nodetypes", SINFO_NODETYPES) if nodetypes else ""
        partitions = load_live(system.run("scontrol-partition", SCONTROL_PARTITIONS), sinfo)
    if not partitions:
        raise ProbeError("no partitions found")
    return partitions


# -- QoS ----------------------------------------------------------------------

QOS_FORMAT = ("name", "grptres", "maxtres", "maxtrespu", "maxjobspu", "maxsubmitpu",
              "maxjobspa", "maxsubmitpa", "maxwall", "priority", "preempt", "maxtresmins", "flags")
SACCTMGR_QOS = ["sacctmgr", "-nP", "show", "qos", "format=" + ",".join(QOS_FORMAT)]


def tres_nodes(tres):
    match = re.search(r"(?:^|,)node=(\d+)", tres)
    return int(match.group(1)) if match else None


def load_qos(text):
    """The limits of every QoS, from the output of SACCTMGR_QOS."""
    def number(value):
        return int(value) if value else None

    qos = OrderedDict()
    for line in text.splitlines():
        if not line:
            continue
        values = dict(zip(QOS_FORMAT, line.split("|")))
        qos[values["name"]] = {
            "name": values["name"],
            "grp_nodes": tres_nodes(values["grptres"]),
            "job_nodes": tres_nodes(values["maxtres"]),
            "job_node_minutes": tres_nodes(values["maxtresmins"]),
            "user_nodes": tres_nodes(values["maxtrespu"]),
            "user_jobs": number(values["maxjobspu"]),
            "user_submit": number(values["maxsubmitpu"]),
            "account_jobs": number(values["maxjobspa"]),
            "account_submit": number(values["maxsubmitpa"]),
            "maxwall": values["maxwall"] or None,
            "priority": number(values["priority"]),
            "preempt": name_list(values["preempt"]) or [],
            # Without DenyOnLimit, a job over a limit of the QoS is accepted and
            # stays pending; with it, the job is rejected at submission.
            "deny_on_limit": "DenyOnLimit" in values["flags"].split(","),
        }
    return qos


def qos_blocked(qos):
    """A QoS that lets no job run, such as the one used to stop a project."""
    return 0 in (qos["user_jobs"], qos["user_submit"], qos["account_jobs"], qos["account_submit"])


SCONTROL_QOS_USAGE = ["scontrol", "show", "assoc_mgr", "flags=qos"]


def load_qos_usage(text):
    """Nodes held by the running jobs of each QoS that has a group limit on
    nodes, from the output of SCONTROL_QOS_USAGE: name -> (limit, in use)."""
    usage, name = OrderedDict(), None
    for line in text.splitlines():
        match = re.match(r"^QOS=(.+)\(\d+\)\s*$", line)
        if match:
            name = match.group(1)
            continue
        match = re.match(r"^\s+GrpTRES=.*?\bnode=(\d+)\((\d+)\)", line)
        if match and name:
            usage[name] = (int(match.group(1)), int(match.group(2)))
    return usage


# -- state --------------------------------------------------------------------

SINFO_STATES = ["sinfo", "--noheader", "-o", "%R|%T|%D"]
SQUEUE_JOBS = ["squeue", "--noheader", "-o", "%P|%T|%r"]


def load_node_states(text):
    """Nodes in each state for each partition: partition -> state -> count.
    The flags that sinfo appends to a state (such as * for not responding) are
    dropped."""
    states = OrderedDict()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        name, state, count = line.split("|")
        state = state.rstrip("*~#!%$@^-+")
        counts = states.setdefault(name, OrderedDict())
        counts[state] = counts.get(state, 0) + int(count)
    return states


def load_jobs(text):
    """Running and pending jobs of each partition. A pending job that was
    submitted to several partitions is counted in each of them."""
    jobs = OrderedDict()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        partitions, state, reason = line.split("|", 2)
        for name in partitions.split(","):
            entry = jobs.setdefault(name, {"running": 0, "pending": 0, "pending_reasons": {}})
            if state == "RUNNING":
                entry["running"] += 1
            elif state == "PENDING":
                entry["pending"] += 1
                entry["pending_reasons"][reason] = entry["pending_reasons"].get(reason, 0) + 1
    return jobs


# -- user ---------------------------------------------------------------------

def sacctmgr_assoc(user, cluster):
    return ["sacctmgr", "-nP", "show", "assoc", "where", "user=" + user, "cluster=" + cluster,
            "format=account,partition,qos,defaultqos"]


def load_assoc(text):
    """The accounts of a user, and the QoS that each can use."""
    accounts = []
    for line in text.splitlines():
        if not line:
            continue
        account, part, qos, default = line.split("|")
        accounts.append({
            "account": account,
            "partition": part or None,
            "qos": name_list(qos) or [],
            "default_qos": default or None,
        })
    return accounts


# -- queue --------------------------------------------------------------------

# The reasons of a pending job that is ready to run and waits for nodes. Slurm
# starts these in the order of their priority. Every other reason is a
# condition of the job itself: a dependency, a hold, a start time, or a limit
# on the number of jobs.
def waits_for_nodes(reason):
    return reason in ("Priority", "Resources") or reason.startswith("QOSGrp") \
        or reason.startswith("AssocGrp")


def timestamp(value):
    """Seconds since the epoch of a time that Slurm printed with
    SLURM_TIME_FORMAT=standard, or None where it printed no time (N/A, Unknown,
    None)."""
    try:
        return int(time.mktime(time.strptime(value.strip(), "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return None


# %A is the job ID that sprio uses; for the pending tasks of a job array it is
# that of the array, and %i shows the tasks (123_[0-9]). The reason is last: it
# can be a sentence.
SQUEUE_QUEUE = ["squeue", "--noheader", "-o", "%A|%F|%i|%P|%T|%a|%u|%q|%D|%Q|%V|%S|%l|%r"]
SQUEUE_ELIGIBLE = ["squeue", "--noheader", "--states=PENDING", "-O", "JobID:30|,EligibleTime:30|"]


def load_queue(text, eligible=""):
    """Every job in the queue. A job array with pending tasks is one entry."""
    since = {}
    for line in eligible.splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) >= 2 and parts[0]:
            since[parts[0]] = timestamp(parts[1])
    jobs = []
    for line in text.splitlines():
        parts = line.strip().split("|", 13)
        if len(parts) < 14:
            continue
        jobs.append({
            "id": parts[0],
            "name": parts[2],
            "time_limit": parts[12],
            "partitions": parts[3].split(","),
            "state": parts[4],
            "account": parts[5],
            "user": parts[6],
            "qos": parts[7],
            "nodes": int(parts[8]) if parts[8].isdigit() else 0,
            "priority": int(parts[9]) if parts[9].isdigit() else None,
            "submitted": timestamp(parts[10]),
            "eligible": since.get(parts[0]),
            # For a running job, when it started; for a pending one, when the
            # scheduler expects to start it, if it has planned that far.
            "start": timestamp(parts[11]),
            "reason": parts[13] if parts[4] == "PENDING" else None,
        })
    return jobs


# %N is the nice value of the job, which is taken off its priority.
SPRIO = ["sprio", "--noheader", "-o", "%i|%r|%Y|%A|%F|%Q|%P|%B|%J|%N"]
SPRIO_FACTORS = ("age", "fairshare", "qos", "partition", "assoc", "job_size", "nice")


def load_sprio(text):
    """The priority of each pending job in each of its partitions, and the
    points that each factor adds to it: (job, partition) -> factors."""
    priorities = {}
    for line in text.splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 10 or not parts[2].isdigit():
            continue
        entry = OrderedDict([("total", int(parts[2]))])
        for name, value in zip(SPRIO_FACTORS, parts[3:]):
            entry[name] = int(value) if value.lstrip("-").isdigit() else 0
        priorities[(parts[0], parts[1])] = entry
    return priorities


SSHARE = ["sshare", "--all", "--parsable2", "--noheader",
          "-o", "Account,User,RawShares,NormShares,RawUsage,EffectvUsage,LevelFS,FairShare"]


def number(value):
    """A number that sshare printed, or None where it printed none or `inf`
    (the level fair share of an account that has used nothing)."""
    try:
        value = float(value)
    except ValueError:
        return None
    return None if math.isinf(value) or math.isnan(value) else value


def load_sshare(text):
    """The fair-share tree: account -> its shares and usage, the accounts above
    it, and the fair-share factor of each of its users. sshare indents the name
    of an account by its depth in the tree."""
    accounts, path = OrderedDict(), []
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) < 8:
            continue
        name = parts[0].strip()
        depth = len(parts[0]) - len(parts[0].lstrip(" "))
        if parts[1]:
            if name in accounts and number(parts[7]) is not None:
                accounts[name]["users"][parts[1]] = number(parts[7])
            continue
        path = path[:depth] + [name]
        accounts[name] = {
            "name": name,
            "parents": path[:-1],
            "shares": number(parts[3]),
            "raw_usage": number(parts[4]),
            "usage": number(parts[5]),
            "level_fs": number(parts[6]),
            "users": OrderedDict(),
        }
    return accounts


def sacct_jobs(jobs):
    return ["sacct", "--allocations", "--noheader", "--parsable2", "--jobs", ",".join(jobs),
            "-o", "JobID,User,Account,Partition,QOS,State,ReqNodes,Timelimit,Submit,Eligible,Start,End,Reason"]


def load_sacct_jobs(text):
    """Jobs from the accounting database, which also has those that have left
    the queue."""
    jobs = []
    for line in text.splitlines():
        parts = line.split("|", 12)
        if len(parts) < 13:
            continue
        jobs.append({
            "id": parts[0],
            "name": parts[0],
            "user": parts[1],
            "account": parts[2],
            "partitions": parts[3].split(","),
            "qos": parts[4],
            # "CANCELLED by 1234" names a user ID.
            "state": parts[5].split(" ")[0],
            "nodes": int(parts[6]) if parts[6].isdigit() else 0,
            "time_limit": parts[7],
            "priority": None,
            "submitted": timestamp(parts[8]),
            "eligible": timestamp(parts[9]),
            "start": timestamp(parts[10]),
            "end": timestamp(parts[11]),
            "last_reason": parts[12] if parts[12] not in ("", "None") else None,
        })
    return jobs


def sacct_waits(days):
    return ["sacct", "--allusers", "--allocations", "--noheader", "--parsable2",
            "--starttime", "now-%ddays" % days, "--endtime", "now",
            "-o", "Partition,Account,Eligible,Start"]


def load_sacct_waits(text, since):
    """How long each job that started after `since` had waited, in seconds from
    when it became eligible to run: [(partition, account, seconds)]."""
    waits = []
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) < 4:
            continue
        eligible, start = timestamp(parts[2]), timestamp(parts[3])
        if eligible is None or start is None or start < since:
            continue
        waits.append((parts[0], parts[1], max(start - eligible, 0)))
    return waits


def sacctmgr_account_qos(accounts, cluster):
    """The associations of the accounts themselves (user=), not of their users."""
    return ["sacctmgr", "-nP", "show", "assoc", "where", "account=" + ",".join(accounts), "user=",
            "cluster=" + cluster, "format=account,qos"]


def load_account_qos(text):
    """The QoS that each account has now: account -> names."""
    accounts = {}
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) < 2 or not parts[0]:
            continue
        names = accounts.setdefault(parts[0], [])
        names.extend(name for name in name_list(parts[1]) or [] if name not in names)
    return accounts
