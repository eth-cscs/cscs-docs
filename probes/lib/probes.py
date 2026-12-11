"""The probes: what each one reports, and how its table is laid out.

A probe has three parts, which are kept apart:

  collect   read the system (system.py, slurm.py)
  model     build() returns the facts as plain data: everything that was
            collected, the values derived from it, and why a derived value is
            what it is. Nothing in the model is about presentation.
  view      the markdown table is a list of columns over the model (views.py);
            the JSON view is the model itself.

The documentation shows a few columns. An agent reads the JSON, which has the
rest: removing a column from a table does not remove it from the model.

Each probe has a scope, which decides where its output may go:

  config    how the system is set up. The only scope that the documentation
            includes, and the only one that is written to generated/.
  state     what the system is doing now, such as idle nodes and pending jobs.
  user      what the person running the probe can use.

Runs on the login nodes, which provide Python 3.6: no f-strings.
"""
import re
import time
from collections import OrderedDict

import slurm
from system import ProbeError

# Version of the JSON that the probes emit. Increase it when a field is renamed,
# removed, or changes meaning; adding a field does not need a new version.
SCHEMA = 1


class Probe(object):
    def __init__(self, name, scope, description, sources, build, rows, columns, fields, hide=None,
                 notes=None):
        self.name = name
        self.scope = scope
        self.description = description
        self.sources = sources      # source ("intended", "live") -> where the facts come from
        self.build = build          # (system, source, publish) -> model
        self.rows = rows            # model -> the rows of the markdown table
        self.columns = columns      # [(header, row -> cell)]
        self.fields = fields        # field of the model -> what it means
        self.hide = hide            # rows -> headers of the columns to leave out, or None
        self.notes = notes          # model -> lines of text to print under the table, or None

    def table_columns(self, rows):
        """The columns of the table of these rows: a column that no row needs,
        such as a limit that no partition of the cluster sets, is left out."""
        hidden = self.hide(rows) if self.hide else ()
        return [(title, cell) for title, cell in self.columns if title not in hidden]


# -- formatting helpers for table cells ---------------------------------------

def code(value):
    return "`%s`" % value


def number(value):
    return "unlimited" if value is None else str(value)


SMALL_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def in_words(count):
    """A count in prose: in words up to nine, in digits from 10, as most
    technical style guides write them. Table cells always use digits."""
    return SMALL_NUMBERS[count] if 0 <= count < len(SMALL_NUMBERS) else str(count)


# -- partitions ---------------------------------------------------------------

def slurm_time(value):
    """A time limit in the form Slurm prints, [days-]hh:mm:ss, or None where
    there is no limit."""
    upper = value.upper()
    if upper in ("UNLIMITED", "INFINITE", "NONE", ""):
        return None
    days, _, rest = value.rpartition("-")
    parts = [int(p) for p in rest.split(":")]
    if days:
        hours, minutes, seconds = (parts + [0, 0])[:3]
    elif len(parts) == 1:
        hours, minutes, seconds = 0, parts[0], 0
    elif len(parts) == 2:
        hours, minutes, seconds = 0, parts[0], parts[1]
    else:
        hours, minutes, seconds = parts
    total = ((int(days or 0) * 24 + hours) * 60 + minutes) * 60 + seconds
    days, total = divmod(total, 86400)
    hours, total = divmod(total, 3600)
    minutes, seconds = divmod(total, 60)
    text = "%02d:%02d:%02d" % (hours, minutes, seconds)
    return "%d-%s" % (days, text) if days else text


def partition_qos(partition, qos):
    name = partition["qos"]
    if name is None:
        return None
    if name not in qos:
        raise ProbeError("partition %s uses QoS %s, which sacctmgr does not report"
                         % (partition["name"], name))
    return qos[name]


def usable_nodes(partition, qos):
    """The most nodes that the jobs of a partition can hold at the same time,
    and the limit that sets it if that is not the size of the partition.

    A partition can list far more nodes than its jobs may use together: the
    limit is then a group limit (GrpTRES) on the partition QoS, or on the QoS
    that jobs in the partition are allowed to use.
    """
    usable, limited_by = partition["nodes"], None
    own = partition_qos(partition, qos)
    if own and own["grp_nodes"] is not None and own["grp_nodes"] < usable:
        usable = own["grp_nodes"]
        limited_by = {"source": "partition QoS", "qos": [own["name"]],
                      "limit": "GrpTRES node=%d" % usable}
    if partition["allowqos"] is not None:
        allowed = [qos[n] for n in partition["allowqos"] if n in qos]
        open_qos = [q for q in allowed if not slurm.qos_blocked(q)]
        if open_qos and all(q["grp_nodes"] is not None for q in open_qos):
            total = sum(q["grp_nodes"] for q in open_qos)
            if total < usable:
                usable = total
                limited_by = {"source": "allowed QoS", "qos": [q["name"] for q in open_qos],
                              "limit": "GrpTRES node=" + "+".join(str(q["grp_nodes"]) for q in open_qos)}
    return usable, limited_by


def qos_job_nodes(entry, group=True):
    """The most nodes that one job under a QoS can use, and the limit that sets
    it: MaxTRES, or GrpTRES, since one job cannot hold more nodes than all the
    jobs of the QoS together. With group=False, only the limit on job size."""
    limits = [(entry["job_nodes"], "MaxTRES")] + ([(entry["grp_nodes"], "GrpTRES")] if group else [])
    limits = [(nodes, name) for nodes, name in limits if nodes is not None]
    if not limits:
        return None, None
    nodes, name = min(limits)
    return nodes, "%s node=%d" % (name, nodes)


def job_nodes(partition, qos, group=True):
    """The most nodes that one job in a partition can use, and what sets it.
    With group=False, only the limits on the size of a job (MaxNodes, MaxTRES),
    not the group limits (GrpTRES) on all the jobs of a QoS together.

    A job that asks for more than a partition limit is rejected at submission
    if EnforcePartLimits is set. A job over a QoS limit is accepted unless the
    QoS has DenyOnLimit, and then stays pending: with reason QOSGrpNodeLimit for
    GrpTRES.
    """
    limit, limited_by = None, None
    if partition["maxnodes"].upper() not in ("UNLIMITED", "INFINITE"):
        limit = int(partition["maxnodes"])
        limited_by = {"source": "partition", "limit": "MaxNodes=%d" % limit}
    own = partition_qos(partition, qos)
    if own:
        nodes, what = qos_job_nodes(own, group)
        if nodes is not None and (limit is None or nodes < limit):
            limit = nodes
            limited_by = {"source": "partition QoS", "qos": [own["name"]], "limit": what}
    # A job runs under one of the allowed QoS, so the partition is limited only
    # if every QoS that lets jobs run has a limit, and then by the largest.
    if partition["allowqos"] is not None:
        allowed = [qos[n] for n in partition["allowqos"] if n in qos]
        open_qos = [q for q in allowed if not slurm.qos_blocked(q)]
        bounds = [qos_job_nodes(q, group) for q in open_qos]
        if open_qos and all(nodes is not None for nodes, _ in bounds):
            nodes = max(n for n, _ in bounds)
            if limit is None or nodes < limit:
                limit = nodes
                limited_by = {"source": "allowed QoS", "qos": [q["name"] for q in open_qos],
                              "limit": ", ".join(what for _, what in bounds)}
    return limit, limited_by


def job_node_minutes(partition, qos):
    """The most node-minutes (nodes times time limit) of one job in a partition,
    set by MaxTRESMins on the partition QoS, and what sets it."""
    own = partition_qos(partition, qos)
    if own is None or own["job_node_minutes"] is None:
        return None, None
    return own["job_node_minutes"], {"source": "partition QoS", "qos": [own["name"]],
                                     "limit": "MaxTRESMins node=%d" % own["job_node_minutes"]}


def qos_model(entry):
    return OrderedDict([
        ("max_nodes_in_use", entry["grp_nodes"]),
        ("max_nodes_per_job", entry["job_nodes"]),
        ("max_node_minutes_per_job", entry["job_node_minutes"]),
        ("max_nodes_per_user", entry["user_nodes"]),
        ("max_running_jobs_per_user", entry["user_jobs"]),
        ("max_submitted_jobs_per_user", entry["user_submit"]),
        ("max_running_jobs_per_account", entry["account_jobs"]),
        ("max_submitted_jobs_per_account", entry["account_submit"]),
        ("max_time", slurm_time(entry["maxwall"]) if entry["maxwall"] else None),
        ("priority", entry["priority"]),
        ("preempts", entry["preempt"]),
        ("blocks_jobs", slurm.qos_blocked(entry)),
        ("deny_on_limit", entry["deny_on_limit"]),
    ])


def build_partitions(system, source, publish):
    partitions = slurm.load_partitions(system, source)
    qos = slurm.load_qos(system.run("sacctmgr-qos", slurm.SACCTMGR_QOS))

    items, used_qos = [], set()
    for partition in sorted(partitions, key=lambda p: p["name"]):
        # Hidden partitions are for staff and services. They are not published,
        # but are reported on the system, where `scontrol` shows them anyway.
        if publish and partition["hidden"]:
            continue
        usable, usable_limit = usable_nodes(partition, qos)
        per_job, per_job_limit = job_nodes(partition, qos)
        node_minutes, node_minutes_limit = job_node_minutes(partition, qos)
        item = OrderedDict([
            ("name", partition["name"]),
            ("default", partition["default"]),
            ("hidden", partition["hidden"]),
            ("nodes", OrderedDict([
                ("pool", partition["nodes"]),
                ("usable", usable),
                ("limited_by", usable_limit),
            ])),
            ("job_nodes", OrderedDict([
                ("max", per_job),
                ("limited_by", per_job_limit),
                ("size_max", job_nodes(partition, qos, group=False)[0]),
            ])),
            ("job_node_minutes", OrderedDict([
                ("max", node_minutes),
                ("limited_by", node_minutes_limit),
            ])),
            ("time", OrderedDict([
                ("default", slurm_time(partition["defaulttime"])),
                ("max", slurm_time(partition["maxtime"])),
            ])),
            ("partition_qos", partition["qos"]),
            ("allowed_qos", partition["allowqos"]),
            ("priority_tier", partition["priority"]),
            ("preempt_mode", partition["preemptmode"]),
            ("oversubscribe", partition["oversubscribe"]),
        ])
        # Account and group names identify projects, so they are reported on
        # the system and left out of what is committed to a public repository.
        if not publish:
            item["allowed_accounts"] = partition["allowaccounts"]
            item["allowed_groups"] = partition["allowgroups"]
        items.append(item)
        used_qos.update(partition["allowqos"] or [])
        if partition["qos"]:
            used_qos.add(partition["qos"])

    return OrderedDict([
        ("partitions", items),
        ("qos", OrderedDict((name, qos_model(qos[name])) for name in sorted(used_qos) if name in qos)),
    ])


# Order of the partitions in the tables: normal first, then the other partitions
# from most nodes to fewest and by name, then debug and xfer. The JSON keeps the
# partitions sorted by name.
FIRST_PARTITIONS = ["normal"]
LAST_PARTITIONS = ["debug", "xfer"]


def partition_order(name, nodes=None):
    """Sort key of a partition in a table, from its name and number of nodes."""
    if name in FIRST_PARTITIONS:
        return (0, FIRST_PARTITIONS.index(name), 0, "")
    if name in LAST_PARTITIONS:
        return (2, LAST_PARTITIONS.index(name), 0, "")
    return (1, 0, -(nodes or 0), name)


def partition_name(row):
    return code(row["name"]) + (" (default)" if row["default"] else "")


def nodes_in_use(row):
    """The QoS limit on the nodes that all the jobs of a partition hold, if
    one is smaller than the partition."""
    return str(row["nodes"]["usable"]) if row["nodes"]["limited_by"] else "-"


def max_time(row):
    text = row["time"]["max"] or "unlimited"
    if row["job_node_minutes"]["max"] is not None:
        text += " (%d node-minutes/job)" % row["job_node_minutes"]["max"]
    return text


PARTITIONS = Probe(
    name="partitions",
    scope="config",
    description="Slurm partitions: how many nodes their jobs can use, job size and time limits, "
                "and the QoS that apply to them.",
    sources={
        "intended": "`slurm.conf` and `sacctmgr show qos`",
        "live": "`scontrol show partition` and `sacctmgr show qos`",
    },
    build=build_partitions,
    rows=lambda model: sorted((p for p in model["partitions"] if not p["hidden"]),
                              key=lambda p: partition_order(p["name"], p["nodes"]["pool"])),
    # Most clusters limit no partition with a QoS group limit: their tables
    # leave the column out.
    hide=lambda rows: () if any(row["nodes"]["limited_by"] for row in rows) else ("Max nodes in use",),
    columns=[
        ("Partition", partition_name),
        ("Nodes", lambda row: str(row["nodes"]["pool"])),
        ("Max nodes in use", nodes_in_use),
        ("Max nodes/job", lambda row: number(row["job_nodes"]["size_max"])),
        ("Default time", lambda row: row["time"]["default"] or "none"),
        ("Max time", max_time),
    ],
    fields=OrderedDict([
        ("partitions[].name", "Name, as passed to --partition."),
        ("partitions[].default", "True for the partition that a job gets when it names none."),
        ("partitions[].hidden", "True for partitions that sinfo does not list; they are for staff and services."),
        ("partitions[].nodes.pool", "Number of nodes that the partition is configured on. Partitions can share nodes."),
        ("partitions[].nodes.usable", "Most nodes that all the jobs of the partition can hold at the same time."),
        ("partitions[].nodes.limited_by", "The limit that makes usable smaller than pool, or null. "
                                          "Jobs waiting on it are pending with reason QOSGrpNodeLimit."),
        ("partitions[].job_nodes.max", "Most nodes that one job can run on, or null for no limit. "
                                       "Includes the QoS group limits (GrpTRES): one job cannot hold "
                                       "more nodes than all the jobs of its QoS together."),
        ("partitions[].job_nodes.size_max", "Most nodes that one job can request under the limits on the size "
                                            "of a job alone (partition MaxNodes, QoS MaxTRES), or null for no "
                                            "limit. Unlike job_nodes.max, it leaves out the group limits, which "
                                            "are shared by all the jobs of a partition: see nodes.usable."),
        ("partitions[].job_nodes.limited_by", "The partition or QoS limit that sets job_nodes.max, or null. "
                                              "For allowed QoS, the limit of each QoS that a job can use; "
                                              "the largest of them applies."),
        ("partitions[].job_node_minutes.max", "Most node-minutes (nodes times time limit) of one job, "
                                              "or null for no limit (MaxTRESMins of the partition QoS)."),
        ("partitions[].job_node_minutes.limited_by", "The QoS limit that sets job_node_minutes.max, or null."),
        ("partitions[].time.default", "Time limit of a job that sets none, as [days-]hh:mm:ss, or null."),
        ("partitions[].time.max", "Longest time limit that a job can request, or null for no limit."),
        ("partitions[].partition_qos", "QoS whose limits apply to every job in the partition, or null. "
                                       "It is not one that a job requests."),
        ("partitions[].allowed_qos", "QoS that a job in the partition can run under (--qos), or null for any."),
        ("partitions[].priority_tier", "Jobs in a partition with a higher tier are scheduled first, "
                                       "and can preempt jobs in a lower tier if preemption is enabled."),
        ("partitions[].preempt_mode", "What happens to a job of this partition that is preempted; "
                                      "OFF if its jobs are never preempted, null for the cluster default."),
        ("partitions[].oversubscribe", "EXCLUSIVE if a job gets whole nodes; otherwise jobs can share a node."),
        ("partitions[].allowed_accounts", "Accounts that can submit to the partition, or null for any. "
                                          "Not published."),
        ("partitions[].allowed_groups", "Unix groups that can submit to the partition, or null for any. "
                                        "Not published."),
        ("qos.<name>", "Limits of each QoS named by a partition; null where there is no limit. "
                       "Read from the accounting database in both the intended and live modes."),
        ("qos.<name>.max_nodes_in_use", "Most nodes that all the jobs running under the QoS can hold (GrpTRES)."),
        ("qos.<name>.max_node_minutes_per_job", "Most node-minutes of one job under the QoS (MaxTRESMins)."),
        ("qos.<name>.blocks_jobs", "True for a QoS that lets no job run, used to stop a project."),
        ("qos.<name>.deny_on_limit", "True if a job over a limit of the QoS is rejected at submission. "
                                     "If false, it is accepted and stays pending, with a reason such as "
                                     "QOSGrpNodeLimit or QOSMaxNodePerJobLimit."),
    ]),
)


# -- Alps node types and Slurm features ---------------------------------------

# The Alps node types, with the names used in the hardware documentation
# (docs/alps/hardware.md), which also gives the sockets and memory of each.
# The tables link to that documentation rather than repeat it.
#
# A node is recognised by the cores per CPU socket and the GPUs that Slurm gives
# it, which differ for every node type. The number of sockets that Slurm gives
# it is not used, because a node can be configured with fewer sockets than it
# has: the sockets per node are those of the hardware.
#
# The memory configurations are those documented for the node type, in GB as
# installed, or None where the documentation gives no figure.
NODE_TYPES = [
    # (name, cores per socket, GPUs per node, sockets per node, memory configurations)
    ("gh200", 72, 4, 4, None),
    ("zen2", 64, 0, 2, [256, 512]),
    ("a100", 64, 4, 1, [512]),
    ("mi200", 64, 8, 1, [512]),
    ("mi300", 24, 4, 4, [512]),
]
NODE_TYPE_REFS = {
    "gh200": "ref-alps-gh200-node",
    "zen2": "ref-alps-zen2-node",
    "a100": "ref-alps-a100-node",
    "mi200": "ref-alps-mi200-node",
    "mi300": "ref-alps-mi300-node",
}

# The Slurm features that users select with --constraint, in the sets that the
# documentation describes. A node that has any feature of a set is shown with
# the set, linked to its documentation. Other features (gh, gpu, the CPU model)
# say nothing that the node type does not, and are only in the JSON.
FEATURE_SETS = OrderedDict([
    ("vboost", (["nvidia_vboost_enabled", "nvidia_vboost_disabled"], "ref-slurm-features-vboost")),
    ("thp", (["thp_always", "thp_madvise", "thp_never"], "ref-slurm-features-thp")),
    # GPU partitioning of MI300A nodes, so far only documented for Beverin.
    ("amdgpu", (["amdgpu_spx", "amdgpu_tpx", "amdgpu_cpx"], "ref-cluster-beverin-gpu-partitioning")),
])


def node_type(node):
    gpus = slurm.gpu_count(node["gres"])
    for entry in NODE_TYPES:
        if (entry[1], entry[2]) == (node["cores_per_socket"], gpus):
            return entry
    raise ProbeError("node %s, with %d cores per socket and %d GPUs, is not a known Alps node type; "
                     "add it to NODE_TYPES in probes.py" % (node["name"], node["cores_per_socket"], gpus))


def memory_configuration(node, name, configurations):
    """The documented memory configuration of a node: the smallest that holds
    the memory that Slurm schedules on it, which is always less than is
    installed, because some is kept for the operating system. A node with a
    failed DIMM is still given the configuration that it was built with."""
    if configurations is None:
        return None
    for size in sorted(configurations):
        if node["memory_mib"] <= size * 1024:
            return size
    raise ProbeError("node %s has %d MiB of memory, more than any documented configuration of %s"
                     % (node["name"], node["memory_mib"], name))


def feature_sets(features):
    return [name for name, (members, _) in FEATURE_SETS.items() if set(members) & set(features)]


def node_type_link(name, memory):
    """The node type, linked to its hardware documentation. The memory is part
    of the name only for a node type that comes with more than one."""
    configurations = [entry[4] for entry in NODE_TYPES if entry[0] == name][0]
    text = "%s %d GB" % (name, memory) if configurations and len(configurations) > 1 else name
    return "[%s][%s]" % (text, NODE_TYPE_REFS[name])


# -- node types ---------------------------------------------------------------

def build_nodetypes(system, source, publish):
    partitions = slurm.load_partitions(system, source, nodetypes=True)
    # Nodes whose configured memory differs by less than the rounding to GB are
    # one node type, so small per-node differences do not split a row.
    groups = {}
    for partition in partitions:
        if partition["hidden"]:
            continue
        for (cpus, memory, gres, features, cores), nodes in partition["nodetypes"].items():
            key = (partition["name"], int(cpus), int(round(int(memory) / 1024.0)), gres,
                   tuple(sorted(f for f in features.split(",") if f)), int(cores))
            # The configured memory is kept to find the documented memory
            # configuration, which the rounding to GB cannot change.
            group = groups.setdefault(key, {"nodes": 0, "memory_mib": int(memory)})
            group["nodes"] += nodes
    # Within a partition, the configuration with the most nodes comes first.
    items = []
    for (name, cpus, memory, gres, features, cores), group in sorted(
            groups.items(), key=lambda group: (group[0][0], -group[1]["nodes"], group[0])):
        nodes = group["nodes"]
        node = {"name": "of partition %s" % name, "cores_per_socket": cores,
                "gres": gres, "memory_mib": group["memory_mib"]}
        kind, _, _, _, configurations = node_type(node)
        items.append(OrderedDict([
            ("partition", name),
            ("nodes", nodes),
            ("type", kind),
            ("installed_memory_gb", memory_configuration(node, kind, configurations)),
            ("cpus", cpus),
            ("memory_gb", memory),
            ("gres", gres or None),
            ("features", list(features)),
            ("feature_sets", feature_sets(features)),
        ]))
    return OrderedDict([("nodetypes", items)])


def nodetype_rows(model):
    """One row for each node type and feature sets in a partition: entries that
    differ only in what the table does not show, such as a node configured with
    a little less memory, are counted together."""
    rows = OrderedDict()
    for entry in model["nodetypes"]:
        key = (entry["partition"], entry["type"], entry["installed_memory_gb"], tuple(entry["feature_sets"]))
        if key in rows:
            rows[key]["nodes"] += entry["nodes"]
        else:
            rows[key] = OrderedDict(entry)
    # The sort is stable, so the rows of a partition keep their order.
    totals = {}
    for row in rows.values():
        totals[row["partition"]] = totals.get(row["partition"], 0) + row["nodes"]
    return sorted(rows.values(), key=lambda row: partition_order(row["partition"], totals[row["partition"]]))


NODETYPES = Probe(
    name="nodetypes",
    scope="config",
    description="Hardware of the nodes in each partition, and the features that --constraint can select.",
    sources={
        "intended": "`slurm.conf`",
        "live": "`sinfo -o \"%R|%D|%c|%m|%G|%f|%Y\"`",
    },
    build=build_nodetypes,
    rows=nodetype_rows,
    columns=[
        ("Partition", lambda row: code(row["partition"])),
        ("Nodes", lambda row: str(row["nodes"])),
        ("Node type", lambda row: node_type_link(row["type"], row["installed_memory_gb"])),
        ("Features", lambda row: ", ".join("[%s][%s]" % (name, FEATURE_SETS[name][1])
                                           for name in row["feature_sets"]) or "none"),
    ],
    fields=OrderedDict([
        ("nodetypes[]", "One entry for each configuration of node in each partition."),
        ("nodetypes[].nodes", "Number of nodes of the partition with this configuration."),
        ("nodetypes[].type", "Alps node type: gh200, zen2, a100, mi200 or mi300. "
                             "Its hardware is described in the Alps hardware documentation."),
        ("nodetypes[].installed_memory_gb", "Memory installed in the node, as documented for the node type, "
                                            "or null where the documentation gives no figure."),
        ("nodetypes[].cpus", "CPUs that Slurm schedules on the node (cores, or hardware threads)."),
        ("nodetypes[].memory_gb", "Memory that Slurm schedules on the node, rounded to GB."),
        ("nodetypes[].gres", "Generic resources, e.g. gpu:4 for four GPUs, or null."),
        ("nodetypes[].features", "Features that can be requested with --constraint."),
        ("nodetypes[].feature_sets", "The documented sets of features that the node has: vboost "
                                     "(nvidia_vboost_*), thp (thp_*) and amdgpu (amdgpu_*, GPU partitioning)."),
    ]),
)


# -- nodes --------------------------------------------------------------------

# Partitions whose nodes only move data. A node that is in no other partition
# that users can see is a data transfer node: it runs no compute jobs, so the
# table of nodes leaves it out, and says so under the table.
DATA_TRANSFER_PARTITIONS = ["xfer"]


def data_transfer_node(node, hidden):
    visible = [name for name in node["partitions"] if name not in hidden]
    return bool(visible) and all(name in DATA_TRANSFER_PARTITIONS for name in visible)


def build_nodes(system, source, publish):
    hidden = set(p["name"] for p in slurm.load_partitions(system, source) if p["hidden"])
    groups = OrderedDict()
    for node in slurm.load_nodes(system, source):
        name, _, _, sockets, configurations = node_type(node)
        key = (name, memory_configuration(node, name, configurations), data_transfer_node(node, hidden))
        group = groups.setdefault(key, {"nodes": 0, "sockets": 0, "gpus": 0,
                                        "slurm_sockets": set(), "memory": set()})
        group["nodes"] += 1
        group["sockets"] += sockets
        group["gpus"] += slurm.gpu_count(node["gres"])
        group["slurm_sockets"].add(node["sockets"])
        group["memory"].add(int(round(node["memory_mib"] / 1024.0)))

    # Compute nodes first, then in the order of NODE_TYPES, then from the
    # smallest memory.
    order = [entry[0] for entry in NODE_TYPES]
    items = []
    for (name, memory, transfer), group in sorted(
            groups.items(), key=lambda item: (item[0][2], order.index(item[0][0]), item[0][1] or 0)):
        items.append(OrderedDict([
            ("type", name),
            ("installed_memory_gb", memory),
            ("data_transfer", transfer),
            ("nodes", group["nodes"]),
            ("sockets", group["sockets"]),
            ("gpus", group["gpus"]),
            ("memory_gb", sorted(group["memory"])),
            ("slurm_sockets_per_node", sorted(group["slurm_sockets"])),
        ]))
    return OrderedDict([("nodes", items)])


def nodes_notes(model):
    """A line under the table for the data transfer nodes that it leaves out."""
    transfer = [entry for entry in model["nodes"] if entry["data_transfer"]]
    if not transfer:
        return []
    count = sum(entry["nodes"] for entry in transfer)
    kinds = sorted(set(entry["type"] for entry in transfer), key=[e[0] for e in NODE_TYPES].index)
    links = " and ".join("[%s][%s]" % (kind, NODE_TYPE_REFS[kind]) for kind in kinds)
    partitions = " and ".join(code(name) for name in DATA_TRANSFER_PARTITIONS)
    return ["In addition, %s %s %s reserved for data transfer in the %s partition, "
            "and cannot run compute jobs."
            % (in_words(count), links, "node is" if count == 1 else "nodes are", partitions)]


NODES = Probe(
    name="nodes",
    scope="config",
    description="The nodes of the cluster: how many of each Alps node type and memory configuration, "
                "and their CPU sockets and GPUs.",
    sources={
        "intended": "`slurm.conf`",
        "live": "`scontrol show node`",
    },
    build=build_nodes,
    rows=lambda model: [entry for entry in model["nodes"] if not entry["data_transfer"]],
    notes=nodes_notes,
    columns=[
        ("Node type", lambda row: "[%s][%s]" % (row["type"], NODE_TYPE_REFS[row["type"]])),
        ("Memory", lambda row: "%d GB" % row["installed_memory_gb"] if row["installed_memory_gb"] else "--"),
        ("Nodes", lambda row: str(row["nodes"])),
        ("CPU sockets", lambda row: str(row["sockets"])),
        ("GPUs", lambda row: str(row["gpus"]) if row["gpus"] else "none"),
    ],
    fields=OrderedDict([
        ("nodes[]", "One entry for each Alps node type and memory configuration. Every node that Slurm "
                    "defines is counted once, whether or not it is in a partition."),
        ("nodes[].type", "Alps node type: gh200, zen2, a100, mi200 or mi300."),
        ("nodes[].installed_memory_gb", "Memory installed in each node, as documented for the node type, "
                                        "or null where the documentation gives no figure."),
        ("nodes[].data_transfer", "Whether these are data transfer nodes: nodes that are only in a "
                                  "partition for moving data, such as xfer, and run no compute jobs."),
        ("nodes[].nodes", "Number of nodes."),
        ("nodes[].sockets", "CPU sockets of all the nodes, from the hardware of the node type."),
        ("nodes[].gpus", "GPUs of all the nodes, as Slurm counts them (--gpus)."),
        ("nodes[].memory_gb", "The memory that Slurm schedules on these nodes, rounded to GB: less than "
                              "installed_memory_gb, because some is kept for the operating system. "
                              "More than one value means that some nodes are configured with less."),
        ("nodes[].slurm_sockets_per_node", "Sockets per node in the Slurm configuration. A value other "
                                           "than that of the hardware is a configuration error."),
    ]),
)


# -- file systems -------------------------------------------------------------

# The storage that the standard environment variables point to, described with
# the names used in the storage documentation.
#
# The variables are the starting point, rather than the list of mounts: users
# and their tools reach storage through $SCRATCH, $STORE and $HOME, and many
# mounts (other tenants' Store, application areas) are not for general use.
# Variables that point to the same path ($STORE and $PROJECT) share an entry, so
# that every name the docs use appears without repeating the storage.
FILESYSTEM_VARIABLES = OrderedDict([
    # variable -> (documented file system, is its previous location)
    ("HOME", ("home", False)),
    ("SCRATCH", ("scratch", False)),
    ("SCRATCH_OLD", ("scratch", True)),
    ("STORE", ("store", False)),
    ("PROJECT", ("store", False)),
])

# The Alps storage system that serves a mount point: (test, name, technology,
# expected fstype). The expected fstype guards the mapping: a path that is
# mounted differently than documented fails the probe instead of being described
# wrongly.
STORAGE_SYSTEMS = [
    (lambda mount: mount.startswith("/capstor/"), "capstor", "Lustre", "lustre"),
    (lambda mount: mount.startswith("/iopsstor/"), "iopsstor", "Lustre", "lustre"),
    (lambda mount: mount.startswith("/ritom/"), "ritom", "VAST", "nfs"),
    (lambda mount: mount == "/users", "vadret", "VAST", "nfs"),
]


def path_template(system, variable, path):
    """The path with the parts that belong to whoever runs the probe replaced
    by placeholders, so that it can be published and applies to every user."""
    # The Store path is /capstor/store/<tenant>/<customer>/<group_id>, the names
    # defined in the Store documentation. The tenant is a property of the
    # platform (cscs on HPCP), the customer and group are not.
    match = re.match(r"^(/capstor/store/[^/]+)/", path)
    if FILESYSTEM_VARIABLES[variable][0] == "store" and match:
        return match.group(1) + "/<customer>/<group_id>"
    path = re.sub(r"/%s\b" % re.escape(system.user()), "/$USER", path)
    return re.sub(r"/%s\b" % re.escape(system.group()), "/$GROUP", path)


def build_filesystems(system, source, publish):
    # Group the variables by the path they point to, in the order listed.
    paths = OrderedDict()
    for variable in FILESYSTEM_VARIABLES:
        path = system.env(variable)
        if path:
            paths.setdefault(path, []).append(variable)

    items = []
    for path, variables in paths.items():
        variable = variables[0]
        if not system.exists(path):
            raise ProbeError("$%s points to %s, which does not exist" % (variable, path))
        # findmnt is used rather than `mount` because `mount` output contains
        # NFS server addresses and Lustre MGS NIDs, which must not be committed
        # to a public repository.
        found = system.run("findmnt-" + variable, ["findmnt", "--noheadings", "--output",
                                                   "TARGET,FSTYPE", "--target", path]).split()
        if len(found) != 2:
            raise ProbeError("findmnt does not report a mount for $%s (%s)" % (variable, path))
        mount, fstype = found
        for matches, storage, technology, expected in STORAGE_SYSTEMS:
            if matches(mount):
                break
        else:
            raise ProbeError("$%s is on unrecognised mount %s; add it to STORAGE_SYSTEMS in probes.py"
                             % (variable, mount))
        if fstype != expected:
            raise ProbeError("$%s is on %s with type %s, expected %s for %s"
                             % (variable, mount, fstype, expected, storage))
        filesystem, previous = FILESYSTEM_VARIABLES[variable]
        item = OrderedDict([
            ("variables", variables),
            ("filesystem", filesystem),
            ("previous_location", previous),
            ("path_template", path_template(system, variable, path)),
            ("storage", storage),
            ("technology", technology),
            ("fstype", fstype),
        ])
        if not publish:
            item["path"] = path
        items.append(item)
    return OrderedDict([("filesystems", items)])


# The names and links that the documentation uses for the file systems and the
# storage systems: (name, anchor), and the guide for the technology if any.
FILESYSTEM_DOCS = {
    "home": "[Home][ref-storage-home]",
    "scratch": "[Scratch][ref-storage-scratch]",
    "store": "[Store][ref-storage-store]",
}
STORAGE_DOCS = {
    "capstor": ("[Capstor][ref-alps-capstor]", "ref-guides-storage-lustre"),
    "iopsstor": ("[Iopsstor][ref-alps-iopsstor]", "ref-guides-storage-lustre"),
    "ritom": ("[Ritom][ref-alps-ritom]", "ref-guides-storage-vast-ritom"),
    "vadret": ("[Vadret][ref-alps-vadret]", None),
}


def filesystem_type(row):
    guide = STORAGE_DOCS[row["storage"]][1]
    return "[%s][%s]" % (row["technology"], guide) if guide else row["technology"]


FILESYSTEMS = Probe(
    name="filesystems",
    scope="config",
    description="The storage that $HOME, $SCRATCH and $STORE point to.",
    sources={
        "intended": "`findmnt -T` on the paths in `$HOME`, `$SCRATCH`, `$SCRATCH_OLD`, `$STORE` and `$PROJECT`",
        "live": "`findmnt -T` on the paths in `$HOME`, `$SCRATCH`, `$SCRATCH_OLD`, `$STORE` and `$PROJECT`",
    },
    build=build_filesystems,
    rows=lambda model: model["filesystems"],
    columns=[
        ("Variable", lambda row: ", ".join(code("$" + v) for v in row["variables"])),
        ("File system", lambda row: FILESYSTEM_DOCS[row["filesystem"]]
            + (" (previous location)" if row["previous_location"] else "")),
        ("Path", lambda row: code(row["path_template"])),
        ("Storage", lambda row: STORAGE_DOCS[row["storage"]][0]),
        ("Type", filesystem_type),
    ],
    fields=OrderedDict([
        ("filesystems[].variables", "Environment variables that point to the path."),
        ("filesystems[].filesystem", "The documented file system: home, scratch or store. "
                                     "Its quota, cleanup and backup policies are in the storage documentation."),
        ("filesystems[].previous_location", "True for a file system that has moved and is kept for migration."),
        ("filesystems[].path_template", "The path, with placeholders for the user, group and customer."),
        ("filesystems[].path", "The path for the person running the probe. Not published."),
        ("filesystems[].storage", "Alps storage system that hosts it: capstor, iopsstor, ritom or vadret."),
        ("filesystems[].technology", "Lustre or VAST."),
    ]),
)


# -- versions -----------------------------------------------------------------

def build_versions(system, source, publish):
    def output(name, argv):
        return system.run("version-" + name, argv, required=False).split()

    def word(words, index):
        return words[index] if words and -len(words) <= index < len(words) else None

    os_release = re.search(r'(?m)^PRETTY_NAME="(.*)"', system.read("os-release", "/etc/os-release"))
    tools = [
        ("slurm", "Slurm", word(output("slurm", ["sinfo", "--version"]), 1)),
        ("uenv", "uenv", word(output("uenv", ["uenv", "--version"]), 0)),
        ("container-engine", "Container engine", word(output("container-engine", ["sarusctl", "--version"]), -1)),
        ("enroot", "enroot", word(output("enroot", ["enroot", "version"]), 0)),
        ("podman", "podman", word(output("podman", ["podman", "--version"]), 2)),
        ("os", "Operating system", os_release.group(1) if os_release else None),
        ("kernel", "Kernel", word(output("kernel", ["uname", "-r"]), 0)),
        ("architecture", "Architecture", word(output("architecture", ["uname", "-m"]), 0)),
    ]
    return OrderedDict([("tools", [
        OrderedDict([("id", key), ("name", name), ("version", version)]) for key, name, version in tools
    ])])


VERSIONS = Probe(
    name="versions",
    scope="config",
    description="Versions of the tools that a job script or environment definition depends on.",
    sources={
        "intended": "the version output of each tool",
        "live": "the version output of each tool",
    },
    build=build_versions,
    rows=lambda model: model["tools"],
    columns=[
        ("Tool", lambda row: row["name"]),
        ("Version", lambda row: code(row["version"] or "not available")),
    ],
    fields=OrderedDict([
        ("tools[].id", "Stable identifier of the tool."),
        ("tools[].version", "Version installed for every user, or null if the tool is not available."),
    ]),
)


# -- usage (state) ------------------------------------------------------------

def build_usage(system, source, publish):
    partitions = slurm.load_partitions(system, "live")
    states = slurm.load_node_states(system.run("sinfo-states", slurm.SINFO_STATES))
    jobs = slurm.load_jobs(system.run("squeue-jobs", slurm.SQUEUE_JOBS))
    qos_usage = slurm.load_qos_usage(system.run("scontrol-qos-usage", slurm.SCONTROL_QOS_USAGE,
                                                required=False))
    queue = load_queue(system)

    items = []
    for partition in sorted(partitions, key=lambda p: p["name"]):
        name = partition["name"]
        if name not in states:
            continue
        counts = states[name]
        counted = jobs.get(name, {"running": 0, "pending": 0, "pending_reasons": {}})
        running = [job for job in queue if job["state"] == "RUNNING" and name in job["partitions"]]
        waiting = [job for job in queue if job["state"] == "PENDING" and name in job["partitions"]
                   and slurm.waits_for_nodes(job["reason"])]
        by_user = {}
        for job in running:
            by_user[job["user"]] = by_user.get(job["user"], 0) + job["nodes"]
        # The nodes that the QoS of the partition still allows its jobs to take.
        headroom = None
        if partition["qos"] in qos_usage:
            limit, used = qos_usage[partition["qos"]]
            headroom = OrderedDict([("qos", partition["qos"]), ("limit", limit), ("in_use", used),
                                    ("free", max(limit - used, 0))])
        items.append(OrderedDict([
            ("name", name),
            ("nodes", OrderedDict([
                ("total", sum(counts.values())),
                ("idle", counts.get("idle", 0)),
                ("by_state", OrderedDict(sorted(counts.items()))),
            ])),
            ("qos_nodes", headroom),
            ("jobs", OrderedDict([
                ("running", counted["running"]),
                ("pending", counted["pending"]),
                ("pending_reasons", OrderedDict(sorted(counted["pending_reasons"].items(),
                                                       key=lambda item: (-item[1], item[0])))),
            ])),
            ("running", OrderedDict([
                ("nodes", sum(job["nodes"] for job in running)),
                # The user is not named: the number answers whether one person
                # holds the partition.
                ("largest_user_nodes", max(by_user.values()) if by_user else 0),
                ("by_account", by_account(running)),
            ])),
            ("waiting", OrderedDict([
                ("jobs", len(waiting)),
                ("nodes", sum(job["nodes"] for job in waiting)),
                ("by_account", by_account(waiting)),
            ])),
        ]))
    return OrderedDict([
        ("partitions", items),
        ("qos", OrderedDict(
            (name, OrderedDict([("limit", limit), ("in_use", used), ("free", max(limit - used, 0))]))
            for name, (limit, used) in sorted(qos_usage.items()))),
    ])


def usage_qos_cell(row):
    if not row["qos_nodes"]:
        return ""
    return "%d of %d" % (row["qos_nodes"]["in_use"], row["qos_nodes"]["limit"])


USAGE = Probe(
    name="usage",
    scope="state",
    description="What the cluster is doing now: idle nodes, how much of each QoS node limit is in use, "
                "and the running and pending jobs of each partition.",
    sources={"live": "`sinfo`, `squeue` and `scontrol show assoc_mgr flags=qos`"},
    build=build_usage,
    rows=lambda model: sorted(model["partitions"],
                              key=lambda p: partition_order(p["name"], p["nodes"]["total"])),
    columns=[
        ("Partition", lambda row: code(row["name"])),
        ("Nodes", lambda row: str(row["nodes"]["total"])),
        ("Idle nodes", lambda row: str(row["nodes"]["idle"])),
        ("QoS nodes in use", usage_qos_cell),
        ("Running jobs", lambda row: str(row["jobs"]["running"])),
        ("Pending jobs", lambda row: str(row["jobs"]["pending"])),
    ],
    fields=OrderedDict([
        ("partitions[].nodes.idle", "Nodes that are free now. Partitions can share nodes, so the same idle node "
                                    "can be counted in several partitions."),
        ("partitions[].nodes.by_state", "Number of nodes in each Slurm node state."),
        ("partitions[].qos_nodes", "Use of the node limit of the partition QoS, or null if it has none. "
                                   "When free is 0, new jobs wait with reason QOSGrpNodeLimit even if nodes are idle."),
        ("partitions[].jobs.pending_reasons", "Number of pending jobs for each reason that squeue gives, "
                                              "most common first. A job submitted to several partitions is "
                                              "counted in each."),
        ("partitions[].running.nodes", "Nodes held by the running jobs of the partition."),
        ("partitions[].running.largest_user_nodes", "Nodes held by the one user who holds the most. "
                                                    "No partition limits the nodes of a user unless "
                                                    "the partitions probe shows max_nodes_per_user."),
        ("partitions[].running.by_account", "The five accounts (projects) that hold the most nodes, "
                                            "with their running jobs. Compare them with the fairshare "
                                            "probe."),
        ("partitions[].waiting", "The pending jobs that are ready to run and wait for nodes (reason "
                                 "Priority, Resources, QOSGrp* or AssocGrp*), their nodes, and the five "
                                 "accounts with the most. A job array with pending tasks is one job. "
                                 "The other pending jobs wait for a dependency, a hold, a start time "
                                 "or a limit on jobs."),
        ("qos.<name>", "Nodes in use against the group node limit of every QoS that has one."),
    ]),
)


# -- the queue: jobs, priority and fair share (state) ---------------------------

def load_queue(system):
    return slurm.load_queue(system.run("squeue-queue", slurm.SQUEUE_QUEUE),
                            system.run("squeue-eligible", slurm.SQUEUE_ELIGIBLE, required=False))


def by_account(jobs, top=5):
    """The accounts with the most nodes among these jobs, largest first."""
    totals = {}
    for job in jobs:
        entry = totals.setdefault(job["account"], [0, 0])
        entry[0] += job["nodes"]
        entry[1] += 1
    ranked = sorted(totals.items(), key=lambda item: (-item[1][0], item[0]))[:top]
    return [OrderedDict([("account", account), ("nodes", nodes), ("jobs", count)])
            for account, (nodes, count) in ranked]


def iso(seconds):
    if seconds is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(seconds))


def hours(seconds):
    return None if seconds is None else round(seconds / 3600.0, 1)


def days(value):
    """A Slurm duration ([days-]hh:mm:ss) in days, or None if it is not set or zero."""
    match = re.match(r"^(?:(\d+)-)?(\d+):(\d+):(\d+)$", value or "")
    if not match:
        return None
    d, h, m, sec = (int(part or 0) for part in match.groups())
    total = d + h / 24.0 + m / 1440.0 + sec / 86400.0
    return total or None


def build_priority(system):
    """How the scheduler orders the jobs that wait for nodes: the weights of
    the multifactor priority, and what they mean for a job that waits."""
    config = system.slurm_config()

    def weight(name):
        value = config.get("PriorityWeight" + name, "")
        return int(value) if value.isdigit() else 0

    weights = OrderedDict([("age", weight("Age")), ("fairshare", weight("FairShare")),
                           ("qos", weight("QOS")), ("partition", weight("Partition")),
                           ("assoc", weight("Assoc")), ("job_size", weight("JobSize"))])
    max_age = days(config.get("PriorityMaxAge"))
    per_day = round(weights["age"] / max_age) if max_age and weights["age"] else None
    reset = config.get("PriorityUsageResetPeriod", "NONE").upper()
    return OrderedDict([
        ("type", config.get("PriorityType") or None),
        ("weights", weights),
        ("max_age_days", max_age),
        ("age_points_per_day", per_day),
        ("fairshare_points_per_tenth", round(weights["fairshare"] / 10.0) if weights["fairshare"] else None),
        ("days_of_waiting_per_fairshare_tenth",
         round(weights["fairshare"] / 10.0 / per_day, 1) if per_day and weights["fairshare"] else None),
        ("usage_half_life_days", days(config.get("PriorityDecayHalfLife"))),
        ("usage_reset", None if reset == "NONE" else reset.lower()),
    ])


PRIORITY_FIELDS = [
    ("priority.weights", "Most points that each factor adds to the priority of a job. A factor with weight 0 "
                         "is not used. qos and partition are the same for all the jobs of a QoS or partition."),
    ("priority.max_age_days", "Waiting longer than this adds no more points."),
    ("priority.age_points_per_day", "Points that a job gains for each day that it is eligible and waits."),
    ("priority.fairshare_points_per_tenth", "Points that 0.1 of fair-share factor is worth."),
    ("priority.days_of_waiting_per_fairshare_tenth",
     "Days that a job must wait to gain the points of 0.1 of fair-share factor: a job of a project "
     "with a factor 0.1 higher starts before a job that has waited this much longer."),
    ("priority.usage_half_life_days", "Days after which past usage counts half in the fair share, or null "
                                      "if usage does not decay."),
    ("priority.usage_reset", "When the usage of all projects is set back to zero (e.g. monthly), or null."),
]

REASONS = OrderedDict([
    ("Priority", "Ready to run. Jobs with a higher priority are waiting for the same nodes: see queue[].ahead."),
    ("Resources", "Ready to run and among the next to start in the partition, when nodes become free."),
    ("QOSGrpNodeLimit", "Ready to run. The jobs of the QoS hold all the nodes that it allows (usage probe, "
                        "qos_nodes). Nodes are given in order of priority as running jobs end: see queue[].ahead."),
    ("InvalidQOS", "The QoS of the job cannot be used by its account or in its partition. The job will not "
                   "start as it is."),
    ("MaxJobsPerAccount", "The account already runs as many jobs as its QoS allows. Starts when one ends."),
    ("QOSMaxJobsPerUserLimit", "The user already runs as many jobs as the QoS allows. Starts when one ends."),
    ("JobArrayTaskLimit", "The job array already runs as many tasks as its own limit (%N) allows."),
    ("Dependency", "Waits for another job to end (--dependency). It gains no age priority meanwhile."),
    ("DependencyNeverSatisfied", "The job that it depends on failed or was cancelled. It will not start."),
    ("BeginTime", "Its start time (--begin) is in the future, or it was requeued and waits to be eligible again."),
    ("JobHeldUser", "Held by the user. Release it with `scontrol release`."),
    ("JobHeldAdmin", "Held by an administrator. Ask the service desk."),
    ("ReqNodeNotAvail", "Nodes that it asked for are down, drained or reserved."),
    ("AssocGrpBillingMinutes", "The project has used up its budget."),
])


def reason_means(reason):
    if reason is None:
        return None
    if reason in REASONS:
        return REASONS[reason]
    if reason.startswith("Nodes required for job are DOWN"):
        return "Nodes that it needs are down, drained, or reserved for jobs of a partition with a higher tier."
    if reason.startswith("QOSGrp") or reason.startswith("AssocGrp"):
        return "Ready to run. A limit on what all the jobs of its QoS or account can use together is reached."
    if "held" in reason.lower():
        return "Held after it failed to start. Ask the service desk if it was not held on purpose."
    return None


STOPPED = ("The project of the job is stopped: the only QoS that its account has now lets no job run. The "
           "job will not start, whatever its reason says, until the project is allowed to run jobs again. "
           "The user finds out why it was stopped, in the portal or from the PI of the project. "
           "Submitting the job again does not help.")
STALE_QOS = ("The job has a QoS that its account no longer has (see account_qos): the QoS of the project was "
             "changed after the job was submitted, for example because the project was stopped, or given a "
             "reduced priority. The job will not start as it is. The user finds out what was changed and "
             "why, in the portal or from the PI of the project, before submitting anything again.")


def job_ids(job):
    """The IDs by which a job can be asked for: 123 for all the tasks of an
    array, 123_4 for one of them."""
    return set([job["id"], job["name"], job["name"].split("_")[0]])


def queue_position(job, partition, queue, priorities, weights):
    """The priority of a pending job in one of its partitions, and the jobs
    that Slurm starts before it there."""
    def priority(other):
        factors = priorities.get((other["id"], partition))
        return factors["total"] if factors else other["priority"]

    factors = priorities.get((job["id"], partition))
    entry = OrderedDict([("partition", partition)])
    detail = OrderedDict([("total", priority(job))])
    if factors:
        for name in slurm.SPRIO_FACTORS:
            detail[name] = factors[name]
        detail["fairshare_factor"] = (round(factors["fairshare"] / float(weights["fairshare"]), 3)
                                      if weights["fairshare"] else None)
    entry["priority"] = detail

    waiting = [other for other in queue
               if other["state"] == "PENDING" and partition in other["partitions"]
               and slurm.waits_for_nodes(other["reason"])]
    entry["waiting_jobs"] = len(waiting)
    entry["ahead"] = None
    if slurm.waits_for_nodes(job["reason"]) and detail["total"] is not None:
        ahead = [other for other in waiting
                 if other["id"] != job["id"] and (priority(other) or 0) > detail["total"]]
        own = [other for other in ahead if other["account"] == job["account"]]
        entry["ahead"] = OrderedDict([
            ("jobs", len(ahead)),
            ("nodes", sum(other["nodes"] for other in ahead)),
            ("same_account", OrderedDict([("jobs", len(own)),
                                          ("nodes", sum(other["nodes"] for other in own))])),
            ("by_account", by_account(ahead, 3)),
        ])
    return entry


def build_jobs(system, source, publish):
    user, now = system.user(), system.now()
    asked = system.options.get("jobs") or []
    queue = load_queue(system)
    priorities = slurm.load_sprio(system.run("sprio", slurm.SPRIO, required=False))
    priority = build_priority(system)
    qos = slurm.load_qos(system.run("sacctmgr-qos", slurm.SACCTMGR_QOS))
    partitions = slurm.load_partitions(system, "live")

    def blocked(name):
        return name in qos and slurm.qos_blocked(qos[name])

    if asked:
        selected = [job for job in queue if job_ids(job) & set(asked)]
    else:
        selected = [job for job in queue if job["user"] == user and job["state"] == "PENDING"]
    found = set()
    for job in selected:
        found |= job_ids(job)
    past = []
    missing = [job for job in asked if job not in found]
    if missing:
        past = slurm.load_sacct_jobs(system.run("sacct-jobs", slurm.sacct_jobs(missing), required=False))
        # sacct also returns the other tasks of an array when one is named.
        past = [job for job in past if job_ids(job) & set(missing)]
        for job in past:
            found |= job_ids(job)

    # The QoS that the account of each pending job has now. A project is
    # stopped by replacing the QoS of its account with one that lets no job
    # run. The jobs that it had in the queue keep the QoS that they were
    # submitted with, and Slurm shows them with a reason that reads as if they
    # only had to wait their turn.
    accounts = sorted(set(job["account"] for job in selected if job["state"] == "PENDING"))
    account_qos = {}
    if accounts:
        cluster = system.slurm_config().get("ClusterName") or system.cluster()
        account_qos = slurm.load_account_qos(system.run(
            "sacctmgr-account-qos", slurm.sacctmgr_account_qos(accounts, cluster), required=False))

    items = []
    for job in selected + past:
        pending = job["state"] == "PENDING"
        now_qos = sorted(account_qos.get(job["account"], [])) if pending else []
        stopped = pending and (all(blocked(name) for name in now_qos) if now_qos else blocked(job["qos"]))
        stale = pending and bool(now_qos) and not stopped \
            and (job["qos"] not in now_qos or blocked(job["qos"]))
        meaning = STOPPED if stopped else STALE_QOS if stale else reason_means(job.get("reason"))
        open_qos = [name for name in now_qos if not blocked(name)]
        since = job["eligible"] or job["submitted"]
        until = now if pending else job["start"] or job.get("end")
        item = OrderedDict([
            ("id", job["name"]),
            ("mine", job["user"] == user),
            ("account", job["account"]),
            ("partitions", job["partitions"]),
            ("qos", job["qos"]),
            ("project_stopped", stopped),
            ("account_qos", now_qos),
            ("account_partitions", sorted(
                p["name"] for p in partitions
                if open_qos and (p["allowqos"] is None or set(open_qos) & set(p["allowqos"]))
                and (p["allowaccounts"] is None or job["account"] in p["allowaccounts"]))),
            ("nodes", job["nodes"]),
            ("time_limit", slurm_time(job["time_limit"])),
            ("state", job["state"]),
            ("reason", job.get("reason")),
            ("reason_means", meaning),
            ("submitted", iso(job["submitted"])),
            ("eligible", iso(job["eligible"])),
            ("waited_hours", hours(max(until - since, 0)) if since and until else None),
            ("started", None if pending else iso(job["start"])),
            ("estimated_start", iso(job["start"]) if pending else None),
            ("queue", []),
            # What the accounting database keeps of a job that has left the
            # queue. The priority that it records is not that of the moment
            # the job started, so it is not reported.
            ("last_reason", job["last_reason"] if job in past else None),
        ])
        if pending and job in selected:
            item["queue"] = [queue_position(job, partition, queue, priorities, priority["weights"])
                             for partition in job["partitions"]]
        items.append(item)
    return OrderedDict([
        ("user", user),
        ("now", iso(now)),
        ("priority", priority),
        ("jobs", items),
        ("not_found", [job for job in asked if job not in found]),
    ])


def jobs_priority_cell(row):
    if not row["queue"] or row["queue"][0]["priority"]["total"] is None:
        return ""
    return str(row["queue"][0]["priority"]["total"])


def jobs_ahead_cell(row):
    if not row["queue"] or not row["queue"][0]["ahead"]:
        return ""
    ahead = row["queue"][0]["ahead"]
    return "%d (%d nodes)" % (ahead["jobs"], ahead["nodes"])


JOBS = Probe(
    name="jobs",
    scope="state",
    description="Why jobs wait: the jobs named with --job (default: the pending jobs of the person "
                "running the probe), with what each waits for, how long it has waited, the factors "
                "of its priority, and the jobs that start before it.",
    sources={"live": "`squeue`, `sprio`, `scontrol show config`, and `sacct` for jobs that have left the queue"},
    build=build_jobs,
    rows=lambda model: model["jobs"],
    columns=[
        ("Job", lambda row: code(row["id"])),
        ("Account", lambda row: code(row["account"])),
        ("Partition", lambda row: ", ".join(code(name) for name in row["partitions"])),
        ("Nodes", lambda row: str(row["nodes"])),
        ("State", lambda row: row["state"]),
        ("Reason", lambda row: row["reason"] or ""),
        ("Waited (hours)", lambda row: "" if row["waited_hours"] is None else str(row["waited_hours"])),
        ("Priority", jobs_priority_cell),
        ("Jobs ahead", jobs_ahead_cell),
    ],
    fields=OrderedDict(PRIORITY_FIELDS + [
        ("user", "The person running the probe, who is not always the owner of the jobs asked for."),
        ("now", "When the queue was read. All times are in the time zone of the cluster."),
        ("jobs[]", "One entry for each job. A job array with pending tasks is one entry (123_[0-9]); "
                   "ask for 123 to get all its tasks, running and past ones too."),
        ("jobs[].mine", "Whether the job belongs to the person running the probe. Owners are not named."),
        ("jobs[].qos", "The QoS that the job was submitted with. It does not change when the QoS of its "
                       "account is changed later."),
        ("jobs[].project_stopped", "For a pending job: true if its account now has only a QoS that lets no "
                                   "job run. CSCS gives such a QoS (stop) to a project that is stopped, for "
                                   "example because it has used its budget or has ended. The job will not "
                                   "start, whatever its reason: Slurm shows MaxJobsPerAccount, "
                                   "QOSMaxJobsPerUserLimit or InvalidQOS. Its priority does not matter."),
        ("jobs[].account_qos", "For a pending job: the QoS that its account has now. If the QoS of the job "
                               "is not one of them, or is one that lets no job run while the account has "
                               "others, the job will not start as it is (reason InvalidQOS, or a limit on "
                               "jobs): the project was stopped, given a QoS of reduced priority, or "
                               "started again, after the job was submitted. Empty if not known."),
        ("jobs[].account_partitions", "For a pending job: the partitions in which the account can run "
                                      "jobs with the QoS that it has now. Empty if the project is stopped."),
        ("jobs[].time_limit", "Longest that the job may run, as [days-]hh:mm:ss. Shorter jobs are "
                              "backfilled more easily."),
        ("jobs[].reason", "Why a pending job is not running, as squeue gives it. Slurm sets it when it "
                          "last looked at the job, so of two jobs that wait for the same nodes one can "
                          "show Priority and the other QOSGrpNodeLimit."),
        ("jobs[].reason_means", "What the reason means on these clusters, or null for one that is not "
                                "listed."),
        ("jobs[].eligible", "Since when a pending job is ready to run: after its dependencies and start "
                            "time. Age priority counts from here."),
        ("jobs[].waited_hours", "For a pending job, hours since it became eligible; for others, hours "
                                "from eligible (or submitted) to its start, or to its end if it never "
                                "started."),
        ("jobs[].estimated_start", "When the scheduler now expects to start a pending job, or null if it "
                                   "has not planned it. It changes as jobs are submitted and end early, "
                                   "and can be earlier than queue[].ahead suggests when the job fits in "
                                   "a gap (backfill). Give it to the user as an estimate."),
        ("jobs[].queue[]", "For a pending job, one entry for each partition that it was submitted to. "
                           "Empty for jobs that are not pending."),
        ("jobs[].queue[].priority", "The priority of the job, and the points from each factor (see "
                                    "priority.weights). Only age and fairshare differ between jobs of "
                                    "the same partition and QoS. Factors are missing where sprio does "
                                    "not list the job."),
        ("jobs[].queue[].priority.nice", "Points that the owner of the job took off its priority, with "
                                         "`sbatch --nice=N` or `scontrol update JobId=<id> Nice=N`, to let "
                                         "other jobs go first. 0 unless they did. Compare N with "
                                         "priority.age_points_per_day."),
        ("jobs[].queue[].priority.fairshare_factor", "Fair-share factor of the account of the job, 0 to "
                                                     "1: fairshare points divided by their weight. Low "
                                                     "when the project has used more than its share: "
                                                     "see the fairshare probe."),
        ("jobs[].queue[].waiting_jobs", "Pending jobs of the partition that are ready and wait for nodes."),
        ("jobs[].queue[].ahead", "Of those, the ones with a higher priority, which start first, their "
                                 "nodes, and the three accounts with the most. Null if the job does not "
                                 "wait for nodes. A small job can still start earlier, by backfill."),
        ("jobs[].queue[].ahead.same_account", "The jobs ahead that are of the account of the job itself: "
                                              "the user's own earlier jobs and those of the other members "
                                              "of the project. They have the same fair share, so they are "
                                              "ahead by age, and their owners can let this job pass with "
                                              "nice."),
        ("jobs[].last_reason", "Only for a job that has left the queue: the last reason that it was "
                               "pending for, or null."),
        ("not_found", "Jobs that were asked for and are neither in the queue nor in the accounting "
                      "database, or belong to another user where the cluster hides those."),
    ]),
)


def user_accounts(system):
    """The accounts of the person running the probe. `root` is the top of the
    tree, which staff are also associated with: it is not a project."""
    cluster = system.slurm_config().get("ClusterName") or system.cluster()
    assoc = slurm.load_assoc(system.run("sacctmgr-assoc", slurm.sacctmgr_assoc(system.user(), cluster)))
    names = []
    for entry in assoc:
        if entry["account"] not in names and entry["account"] != "root":
            names.append(entry["account"])
    return names


def build_fairshare(system, source, publish):
    user = system.user()
    asked = system.options.get("accounts") or user_accounts(system)
    tree = slurm.load_sshare(system.run("sshare", slurm.SSHARE))
    queue = load_queue(system)

    items, missing = [], []
    for name in asked:
        if name not in tree:
            missing.append(name)
            continue
        node = tree[name]
        # Fair share compares an account with its siblings. Where each project
        # is alone under a parent of its own, the parent is what is compared.
        level = node
        for parent in [name] + node["parents"][::-1]:
            if tree[parent]["shares"] is not None and tree[parent]["shares"] < 1:
                level = tree[parent]
                break
        factors = sorted(set(node["users"].values()))
        factor = node["users"].get(user, factors[-1] if factors else None)
        usage_to_share = None
        if level["shares"] and level["usage"] is not None:
            usage_to_share = round(level["usage"] / level["shares"], 2)
        partitions = OrderedDict()
        for job in queue:
            if job["account"] != name or job["state"] not in ("RUNNING", "PENDING"):
                continue
            for partition in job["partitions"]:
                entry = partitions.setdefault(partition, OrderedDict([
                    ("running_jobs", 0), ("running_nodes", 0), ("waiting_jobs", 0), ("waiting_nodes", 0),
                    ("other_pending_jobs", 0)]))
                if job["state"] == "RUNNING":
                    entry["running_jobs"] += 1
                    entry["running_nodes"] += job["nodes"]
                elif slurm.waits_for_nodes(job["reason"]):
                    entry["waiting_jobs"] += 1
                    entry["waiting_nodes"] += job["nodes"]
                else:
                    entry["other_pending_jobs"] += 1
        items.append(OrderedDict([
            ("account", name),
            ("member", user in node["users"]),
            ("path", [OrderedDict([("name", parent), ("share", tree[parent]["shares"]),
                                   ("usage", tree[parent]["usage"]), ("level_fs", tree[parent]["level_fs"])])
                      for parent in node["parents"][1:] + [name]]),
            ("compared_as", level["name"]),
            ("share", level["shares"]),
            ("usage", level["usage"]),
            ("usage_to_share", usage_to_share),
            ("level_fs", level["level_fs"]),
            ("fairshare_factor", factor),
            ("fairshare_factor_differs_by_user", len(factors) > 1),
            ("partitions", OrderedDict(sorted(partitions.items()))),
        ]))
    return OrderedDict([
        ("user", user),
        ("priority", build_priority(system)),
        ("accounts", items),
        ("not_found", missing),
    ])


def percent(value):
    return "" if value is None else "%.1f%%" % (100 * value)


FAIRSHARE = Probe(
    name="fairshare",
    scope="state",
    description="Whether projects are ahead of or behind their share of the cluster, which sets the "
                "fair-share part of the priority of their jobs: the accounts named with --account "
                "(default: those of the person running the probe), and what each has in the queue.",
    sources={"live": "`sshare`, `squeue`, `sacctmgr show assoc` and `scontrol show config`"},
    build=build_fairshare,
    rows=lambda model: model["accounts"],
    columns=[
        ("Account", lambda row: code(row["account"])),
        ("Share", lambda row: percent(row["share"])),
        ("Usage", lambda row: percent(row["usage"])),
        ("Usage / share", lambda row: "" if row["usage_to_share"] is None else str(row["usage_to_share"])),
        ("Fair-share factor", lambda row: "" if row["fairshare_factor"] is None
         else str(row["fairshare_factor"])),
        ("Running nodes", lambda row: str(sum(p["running_nodes"] for p in row["partitions"].values()))),
        ("Waiting jobs", lambda row: str(sum(p["waiting_jobs"] for p in row["partitions"].values()))),
    ],
    fields=OrderedDict(PRIORITY_FIELDS + [
        ("accounts[].member", "Whether the person running the probe can submit with the account."),
        ("accounts[].path", "The entries of the fair-share tree from the top down to the account, each "
                            "with its share and usage among the entries next to it under the same parent. "
                            "Slurm compares at the top first: a project in a group that is far ahead of "
                            "its share is behind every project of the other groups."),
        ("accounts[].compared_as", "The entry of path that share, usage, usage_to_share and level_fs "
                                   "below are of: the lowest one that has other entries next to it. It "
                                   "is the account, a parent that holds only this account, or a group of "
                                   "projects (then the numbers are of the whole group, not of this "
                                   "project)."),
        ("accounts[].share", "Fraction of the cluster that the project is meant to use, among the "
                             "projects that it is compared with. It follows from the allocation of the "
                             "project."),
        ("accounts[].usage", "Fraction that it used of what it and the entries next to it used, since the "
                             "last reset and with the decay of priority.usage_reset and "
                             "priority.usage_half_life_days. Usage is of the project: all its members "
                             "together."),
        ("accounts[].usage_to_share", "usage divided by share. Above 1, the project is ahead of its "
                                      "share and its jobs lose priority; 10 means ten times its share."),
        ("accounts[].level_fs", "share divided by usage, as sshare prints it (LevelFS); null if the "
                                "project has used nothing."),
        ("accounts[].fairshare_factor", "0 to 1. Times priority.weights.fairshare, it is the fairshare "
                                        "points of every job of the account, whoever submits it. Slurm "
                                        "ranks every user of the cluster by the level_fs of their "
                                        "account and spreads the factor evenly over the ranks: 0.1 "
                                        "means that 90% of them are better placed. Most have used "
                                        "nothing and rank at the top, so the projects that do run jobs "
                                        "all have low factors, close together. Compare factors between "
                                        "accounts; do not read one as a fraction of a share."),
        ("accounts[].fairshare_factor_differs_by_user", "True if the members of the account do not all "
                                                        "have the same factor; the value given is then "
                                                        "that of the person running the probe, or the "
                                                        "highest."),
        ("accounts[].partitions", "For each partition where the account has jobs: running jobs and "
                                  "their nodes, pending jobs that wait for nodes, and other pending "
                                  "jobs (dependencies, holds, limits on jobs)."),
        ("not_found", "Accounts that were asked for and are not in the fair-share tree of this cluster."),
    ]),
)


def wait_stats(seconds):
    ordered = sorted(seconds)
    count = len(ordered)

    def quantile(q):
        return hours(ordered[min(count - 1, int(count * q))])

    return OrderedDict([
        ("jobs", count),
        ("median", quantile(0.5)),
        ("p75", quantile(0.75)),
        ("p90", quantile(0.9)),
        ("max", hours(ordered[-1])),
        ("over_24h", round(sum(1 for value in ordered if value > 86400) / float(count), 3)),
    ])


# An account with fewer started jobs than this says little about waiting times.
WAITS_MIN_JOBS = 10


def build_waits(system, source, publish):
    period = system.options.get("days") or 7
    accounts = system.options.get("accounts") or user_accounts(system)
    rows = slurm.load_sacct_waits(system.run("sacct-waits", slurm.sacct_waits(period)),
                                  system.now() - period * 86400)
    partitions = OrderedDict()
    for partition, account, seconds in rows:
        entry = partitions.setdefault(partition, {"all": [], "accounts": {}})
        entry["all"].append(seconds)
        entry["accounts"].setdefault(account, []).append(seconds)

    items = []
    for name in sorted(partitions):
        entry = partitions[name]
        stats = dict((account, wait_stats(values)) for account, values in entry["accounts"].items())
        longest = sorted((account for account, stat in stats.items() if stat["jobs"] >= WAITS_MIN_JOBS),
                         key=lambda account: (-stats[account]["median"], account))[:3]

        def account_entry(account):
            return OrderedDict([("account", account)] + list(stats[account].items()))

        item = OrderedDict([("name", name)] + list(wait_stats(entry["all"]).items()))
        item["accounts"] = [account_entry(account) for account in accounts if account in stats]
        item["longest_waits"] = [account_entry(account) for account in longest]
        items.append(item)
    return OrderedDict([("days", period), ("partitions", items)])


WAITS = Probe(
    name="waits",
    scope="state",
    description="How long jobs have waited lately: for the jobs that started in the last --days days "
                "(default 7), the hours from eligible to start in each partition, for all projects and "
                "for the accounts named with --account (default: those of the person running the probe). "
                "Reads the accounting database: takes a few seconds.",
    sources={"live": "`sacct --allusers` and `sacctmgr show assoc`"},
    build=build_waits,
    rows=lambda model: model["partitions"],
    columns=[
        ("Partition", lambda row: code(row["name"])),
        ("Jobs started", lambda row: str(row["jobs"])),
        ("Median wait (hours)", lambda row: str(row["median"])),
        ("90% within (hours)", lambda row: str(row["p90"])),
        ("Waited over 24 hours", lambda row: percent(row["over_24h"])),
    ],
    fields=OrderedDict([
        ("days", "The period: jobs that started in the last this many days."),
        ("partitions[].jobs", "Jobs that started in the partition in the period. Each task of a job "
                              "array is a job. Jobs that are still pending are not counted, so a queue "
                              "that grows looks better here than it is: see the usage and jobs probes."),
        ("partitions[].median", "Hours that half of the jobs waited at most, from eligible to start."),
        ("partitions[].p75", "Hours that 75% of the jobs waited at most."),
        ("partitions[].p90", "Hours that 90% of the jobs waited at most."),
        ("partitions[].max", "Longest wait in hours."),
        ("partitions[].over_24h", "Fraction of the jobs that waited more than 24 hours."),
        ("partitions[].accounts", "The same numbers for the jobs of each account asked for that "
                                    "started jobs in the partition."),
        ("partitions[].longest_waits", "The three accounts with the longest median wait, of those "
                                         "with at least 10 started jobs. Long waits of a few projects "
                                         "next to a short median for all are the effect of fair share: "
                                         "see the fairshare probe."),
    ]),
)


# -- access (user) ------------------------------------------------------------

def build_access(system, source, publish):
    user = system.user()
    cluster = system.slurm_config().get("ClusterName") or system.cluster()
    accounts = slurm.load_assoc(system.run("sacctmgr-assoc", slurm.sacctmgr_assoc(user, cluster)))
    groups = set(system.groups())
    partitions = slurm.load_partitions(system, "live")
    qos = slurm.load_qos(system.run("sacctmgr-qos", slurm.SACCTMGR_QOS))

    items = []
    for partition in sorted(partitions, key=lambda p: p["name"]):
        name = partition["name"]
        allowed = [a for a in accounts
                   if a["partition"] in (None, name)
                   and (partition["allowaccounts"] is None or a["account"] in partition["allowaccounts"])]
        usable_qos = sorted(set(
            q for a in allowed for q in a["qos"]
            if partition["allowqos"] is None or q in partition["allowqos"]))
        open_qos = [q for q in usable_qos if q not in qos or not slurm.qos_blocked(qos[q])]

        reason = None
        if partition["allowgroups"] is not None and not groups & set(partition["allowgroups"]):
            reason = "the partition is restricted to Unix groups that the user is not in"
        elif not accounts:
            reason = "the user has no account on this cluster"
        elif not allowed:
            reason = "none of the user's accounts is allowed in the partition"
        elif not usable_qos:
            reason = "the user's accounts have none of the QoS that the partition allows: " \
                     + ", ".join(partition["allowqos"])
        elif not open_qos:
            reason = "the only QoS that the user can use here lets no job run: " + ", ".join(usable_qos)
        items.append(OrderedDict([
            ("name", name),
            ("can_submit", reason is None),
            ("reason", reason),
            ("accounts", [a["account"] for a in allowed] if reason is None else []),
            ("qos", open_qos if reason is None else []),
        ]))
    return OrderedDict([
        ("user", user),
        ("accounts", [OrderedDict([("account", a["account"]), ("partition", a["partition"]),
                                   ("qos", a["qos"]), ("default_qos", a["default_qos"])])
                      for a in accounts]),
        ("partitions", items),
    ])


ACCESS = Probe(
    name="access",
    scope="user",
    description="What the person running the probe can use: their accounts, and the partitions and QoS "
                "that they can submit to.",
    sources={"live": "`sacctmgr show assoc`, `scontrol show partition` and `id`"},
    build=build_access,
    rows=lambda model: sorted(model["partitions"], key=lambda p: partition_order(p["name"])),
    columns=[
        ("Partition", lambda row: code(row["name"])),
        ("Can submit", lambda row: "yes" if row["can_submit"] else "no"),
        ("Accounts", lambda row: ", ".join(code(a) for a in row["accounts"])),
        ("QoS", lambda row: ", ".join(code(q) for q in row["qos"])),
        ("Reason", lambda row: row["reason"] or ""),
    ],
    fields=OrderedDict([
        ("accounts[]", "The user's Slurm associations: an account (--account), and the QoS it can use."),
        ("accounts[].partition", "Partition that the association is restricted to, or null for all."),
        ("partitions[].can_submit", "Whether the user has an account and a QoS with which a job in the "
                                    "partition can run. It does not check the budget of the account."),
        ("partitions[].reason", "Why the user cannot submit, or null."),
        ("partitions[].accounts", "The user's accounts that the partition accepts."),
        ("partitions[].qos", "QoS that the user can pass to --qos in the partition."),
    ]),
)


PROBES = OrderedDict((probe.name, probe) for probe in
                     (PARTITIONS, NODETYPES, NODES, FILESYSTEMS, VERSIONS, USAGE, ACCESS,
                      JOBS, FAIRSHARE, WAITS))


def published():
    """The probes whose output is written to generated/ and included in
    the documentation: configuration only, never state or anything about a
    user."""
    return [probe for probe in PROBES.values() if probe.scope == "config"]
